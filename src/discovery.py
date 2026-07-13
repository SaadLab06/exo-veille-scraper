"""Discovery loop: iterative actor extraction with saturation detection."""
from __future__ import annotations

import asyncio
import structlog
from typing import TYPE_CHECKING

from src.config import settings
from src.fetcher import fetch_pages_parallel
from src.extractor import extract_actors_from_text
from src.normalizer import merge_mention
from src.models import Actor, ActorMention
from src.llm import get_running_cost, BudgetExceededError

log = structlog.get_logger(__name__)

# Expansion paths to try for each actor's official site
EXPANSION_PATHS = [
    "", "/about", "/about-us", "/company",
    "/blog", "/news", "/press", "/media",
    "/products", "/catalog", "/shop",
]
MAX_PAGES_PER_ACTOR = 6


async def _fake_page_text(url: str) -> str:
    """Return placeholder text for --fake-saturate mode (no real LLM or fetch)."""
    return f"Fake page content for {url}. Contains mentions of Ekso Bionics and Sarcos."


async def discover_actors(
    source_urls: list[str],
    known_actors: list[Actor],
    fake_saturate: bool = False,
) -> tuple[list[Actor], int]:
    """Run the discovery loop.

    Returns (all_actors, iterations_used).
    all_actors is the merged list (seed + discovered).
    """
    actors = list(known_actors)
    frontier: list[str] = list(source_urls)
    visited: set[str] = set()

    prev_rate = 1.0
    iterations = 0
    max_iter = settings.max_iterations
    threshold = settings.saturation_threshold

    while iterations < max_iter:
        iterations += 1
        total_before = len(actors)

        # Filter already-visited URLs
        batch = [u for u in frontier if u not in visited]
        if not batch:
            log.info("frontier_empty", iteration=iterations)
            break

        visited.update(batch)
        frontier = []

        log.info("discovery_iteration_start", iteration=iterations, urls=len(batch))

        # 90% budget guard
        cost = get_running_cost()
        if cost > settings.max_cost_usd * 0.9:
            log.warning("budget_threshold_breached", cost_usd=round(cost, 4), limit_usd=settings.max_cost_usd)
            break

        if fake_saturate:
            # No real HTTP or LLM — generate synthetic mentions
            new_mentions = await _fake_extract_batch(batch, actors)
        else:
            new_mentions = await _real_extract_batch(batch, actors)

        total_after = len(actors)
        new_count = total_after - total_before
        discovery_rate = new_count / max(total_before, 1)

        log.info(
            "discovery_iteration_done",
            iteration=iterations,
            new_actors=new_count,
            total=total_after,
            rate=round(discovery_rate, 3),
        )

        # Saturation check: two consecutive iterations below threshold
        if discovery_rate < threshold and prev_rate < threshold:
            log.info("saturation_reached", iteration=iterations, rate=discovery_rate, prev_rate=prev_rate)
            break

        prev_rate = discovery_rate

        # Queue expansion pages for newly found actors
        if not fake_saturate:
            for actor in actors[total_before:]:
                if actor.official_site:
                    for path in EXPANSION_PATHS[:MAX_PAGES_PER_ACTOR]:
                        expansion_url = actor.official_site.rstrip("/") + path
                        if expansion_url not in visited:
                            frontier.append(expansion_url)

    return actors, iterations


async def _real_extract_batch(urls: list[str], actors: list[Actor]) -> list[ActorMention]:
    """Fetch pages and extract actor mentions."""
    all_mentions = []
    results = await fetch_pages_parallel(urls)
    extraction_tasks = []
    for url, text, needs_playwright in results:
        if needs_playwright:
            log.info("playwright_needed_skipping", url=url)
            continue
        if text:
            extraction_tasks.append((url, text))

    for url, text in extraction_tasks:
        try:
            mentions = await extract_actors_from_text(text, url)
            for mention in mentions:
                await merge_mention(mention, actors, url)
            all_mentions.extend(mentions)
        except BudgetExceededError:
            log.warning("budget_exceeded_stopping_extraction")
            break
        except Exception as e:
            log.error("extraction_batch_error", url=url, error=str(e))

    return all_mentions


async def _fake_extract_batch(urls: list[str], actors: list[Actor]) -> list[ActorMention]:
    """Generate fake mentions for --fake-saturate mode."""
    # In fake mode, we add a couple of synthetic actors in iteration 1, none after
    # This simulates saturation: rate drops to 0 after first iteration
    from src.models import SourceRef
    mentions = []
    for url in urls[:2]:
        for name in ["FakeExo Alpha", "FakeExo Beta"]:
            # Only add if not already in actors
            if any(a.canonical_name == name for a in actors):
                continue
            actor = Actor(
                canonical_name=name,
                sources=[
                    SourceRef(url=url, snippet="fake mention"),
                    SourceRef(url="https://second-source.com", snippet="second fake mention"),
                ],
                confidence_score=0.6,
            )
            actors.append(actor)
            mention = ActorMention(name=name, confidence="medium", source_url=url)
            mentions.append(mention)
    return mentions
