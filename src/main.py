"""Veille Exo CLI — typer entry point."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

import structlog
import typer

from src.config import settings
from src.models import Actor, RunSnapshot
from src.normalizer import partition_confirmed
from src.persistence import (
    load_actors,
    load_seeds,
    save_actors,
    save_run_snapshot,
    save_unconfirmed,
)

log = structlog.get_logger(__name__)
app = typer.Typer(help="Veille Exo - Exoskeleton market actor discovery & Airtable sync")


def _configure_logging():
    import logging
    import structlog
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
    )


@app.command()
def discover(
    fake_saturate: bool = typer.Option(False, "--fake-saturate", help="Run without real LLM (dev/test mode)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Do not persist results"),
):
    """Stage 1-5: Discover actors from seed sources."""
    _configure_logging()
    asyncio.run(_discover_async(fake_saturate=fake_saturate, dry_run=dry_run))


async def _discover_async(fake_saturate: bool = False, dry_run: bool = False):
    from src.discovery import discover_actors

    source_urls, known_actor_dicts = load_seeds()
    existing_actors = load_actors()

    # Merge seed known-actors into existing
    existing_names = {a.canonical_name for a in existing_actors}
    for d in known_actor_dicts:
        if d["name"] not in existing_names:
            actor = Actor(
                canonical_name=d["name"],
                country=d.get("country"),
                segments=d.get("segments", []),
            )
            existing_actors.append(actor)

    log.info("discovery_start", seed_urls=len(source_urls), known_actors=len(existing_actors))

    all_actors, iterations = await discover_actors(
        source_urls=source_urls,
        known_actors=existing_actors,
        fake_saturate=fake_saturate,
    )

    confirmed, unconfirmed = partition_confirmed(all_actors)

    log.info(
        "discovery_complete",
        total=len(all_actors),
        confirmed=len(confirmed),
        unconfirmed=len(unconfirmed),
        iterations=iterations,
    )

    if not dry_run:
        save_actors(confirmed)
        save_unconfirmed(unconfirmed)
        log.info("state_saved", actors_file="data/actors.json", unconfirmed_file="data/unconfirmed.json")

    return all_actors, confirmed, unconfirmed, iterations


@app.command()
def enrich(
    dry_run: bool = typer.Option(False, "--dry-run", help="Do not persist results"),
):
    """Stage 6: Enrich confirmed actors (e-commerce, social, FR distributor)."""
    _configure_logging()
    asyncio.run(_enrich_async(dry_run=dry_run))


async def _enrich_async(dry_run: bool) -> None:
    from src.enricher_v2 import enrich_actors_v2

    actors = load_actors()
    if not actors:
        typer.echo("No actors in data/actors.json to enrich.")
        return
    typer.echo(f"Enriching {len(actors)} actors with v2 pipeline (DuckDuckGo + crawl4ai + DeepSeek)...")
    enriched = await enrich_actors_v2(actors)
    typer.echo(f"Enrichment complete. {len(enriched)} actors processed.")
    if dry_run:
        typer.echo("Dry-run: not persisting changes.")
        return
    save_actors(enriched)
    typer.echo("Persisted to data/actors.json.")
    from src.llm import get_running_cost
    typer.echo(f"Total LLM cost: ${get_running_cost():.4f}")


@app.command()
def sync(
    dry_run: bool = typer.Option(False, "--dry-run", help="Dry run: log what would be synced, skip Airtable write"),
):
    """Stage 7: Sync confirmed actors to Airtable."""
    _configure_logging()
    asyncio.run(_sync_async(dry_run=dry_run))


async def _sync_async(dry_run: bool = False):
    from src.airtable_sync import sync_to_airtable, ensure_acteurs_schema
    actors = load_actors()
    if not actors:
        log.warning("no_actors_to_sync")
        return 0
    if not dry_run:
        result = await ensure_acteurs_schema()
        if result["failed"]:
            log.warning("schema_incomplete", failed=result["failed"])
    upserted = await sync_to_airtable(actors, dry_run=dry_run)
    log.info("sync_complete", upserted=upserted)
    return upserted


@app.command(name="setup-schema")
def setup_schema():
    """Create missing fields in the Airtable Acteurs table via Meta API."""
    _configure_logging()
    asyncio.run(_setup_schema_async())


async def _setup_schema_async():
    from src.airtable_sync import ensure_acteurs_schema
    result = await ensure_acteurs_schema()
    typer.echo(f"created: {result['created']}")
    typer.echo(f"skipped: {result['skipped']}")
    typer.echo(f"failed:  {result['failed']}")
    if result["failed"]:
        typer.echo("ERROR: some fields could not be created. Check PAT scope (schema.bases:write required).")
        raise typer.Exit(1)
    typer.echo("Schema ready.")


@app.command(name="run-all")
def run_all(
    fake_saturate: bool = typer.Option(False, "--fake-saturate", help="Run without real LLM (dev/test mode)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Skip Airtable write, dump JSON only"),
):
    """Full pipeline: discover -> enrich -> sync."""
    _configure_logging()
    asyncio.run(_run_all_async(fake_saturate=fake_saturate, dry_run=dry_run))


async def _run_all_async(fake_saturate: bool = False, dry_run: bool = False):
    from src.llm import get_running_cost
    from src.airtable_sync import sync_to_airtable

    run_id = str(uuid.uuid4())[:8]
    started_at = datetime.utcnow()
    snapshot = RunSnapshot(run_id=run_id, started_at=started_at)

    log.info("run_all_start", run_id=run_id)

    # Stage 1-5: Discover
    try:
        all_actors, confirmed, unconfirmed, iterations = await _discover_async(
            fake_saturate=fake_saturate, dry_run=dry_run
        )
        snapshot.total_actors_confirmed = len(confirmed)
        snapshot.total_actors_unconfirmed = len(unconfirmed)
        snapshot.iterations = iterations
    except Exception as e:
        log.error("discover_failed", error=str(e))
        snapshot.errors.append(f"discover: {e}")
        confirmed = load_actors()

    # Stage 6: Enrich with v2 pipeline (DuckDuckGo + crawl4ai + DeepSeek)
    try:
        from src.enricher_v2 import enrich_actors_v2
        confirmed = await enrich_actors_v2(confirmed)
        if not dry_run:
            save_actors(confirmed)
    except ImportError:
        log.info("enricher_v2_not_available_skipping")
    except Exception as e:
        log.error("enrich_failed", error=str(e))
        snapshot.errors.append(f"enrich: {e}")

    # Stage 7: Sync
    upserted = 0
    if not dry_run:
        try:
            upserted = await _sync_async(dry_run=False)
            snapshot.airtable_upserted = upserted
        except Exception as e:
            log.error("sync_failed", error=str(e))
            snapshot.errors.append(f"sync: {e}")
    else:
        log.info("dry_run_skipping_airtable_sync")

    snapshot.finished_at = datetime.utcnow()
    snapshot.total_cost_usd = get_running_cost()
    save_run_snapshot(snapshot)

    log.info(
        "run_all_complete",
        run_id=run_id,
        confirmed=snapshot.total_actors_confirmed,
        cost_usd=round(snapshot.total_cost_usd, 4),
        airtable_upserted=upserted,
        errors=len(snapshot.errors),
    )
    return snapshot


if __name__ == "__main__":
    app()
