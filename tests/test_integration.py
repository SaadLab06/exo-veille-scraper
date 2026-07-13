"""Phase 13: End-to-end integration tests with mocked LLM and HTTP.

All tests run without real network or LLM calls. CI-friendly (no API keys needed).
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import respx
import httpx

from src.models import Actor, ActorMention, RunSnapshot, SourceRef

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

SEED_PAGE_HTML = """<!DOCTYPE html>
<html><head><title>Exoskeleton Market Overview</title></head>
<body>
<h1>Leading Exoskeleton Companies</h1>
<p>Ekso Bionics is a US-based medical exoskeleton company founded in 2005.
Their flagship product EksoGT is used in rehab hospitals worldwide.</p>
<p>Sarcos Technology builds the Guardian XO full-body industrial exoskeleton
for use in manufacturing and oil-and-gas industries.</p>
<p>Wandercraft is a French company developing lower-limb exoskeletons
like the Atalante X for clinical rehabilitation.</p>
</body></html>
"""

SECOND_PAGE_HTML = """<!DOCTYPE html>
<html><head><title>Exoskeleton Industry Report 2024</title></head>
<body>
<h1>Market Analysis</h1>
<p>Ekso Bionics continues to lead the medical segment with over 300 clinical
installations. Sarcos and Wandercraft are expanding globally.</p>
<p>New entrant German Bionic focuses on smart industrial exosuits with
IoT connectivity for logistics workers.</p>
</body></html>
"""

# Mocked LLM extraction response for page 1 (3 actors)
EXTRACTION_RESPONSE_PAGE1 = json.dumps({
    "actors": [
        {
            "name": "Ekso Bionics",
            "country_hint": "US",
            "segment_hint": "Médical",
            "context_snippet": "medical exoskeleton company, EksoGT for rehab",
            "confidence": "high",
        },
        {
            "name": "Sarcos Technology",
            "country_hint": "US",
            "segment_hint": "Industriel B2B",
            "context_snippet": "Guardian XO full-body industrial exoskeleton",
            "confidence": "high",
        },
        {
            "name": "Wandercraft",
            "country_hint": "FR",
            "segment_hint": "Médical",
            "context_snippet": "Atalante X for clinical rehabilitation",
            "confidence": "high",
        },
    ],
    "distributors_mentioned": [],
})

# Mocked LLM extraction response for page 2 (confirms Ekso+Sarcos, adds German Bionic)
EXTRACTION_RESPONSE_PAGE2 = json.dumps({
    "actors": [
        {
            "name": "Ekso Bionics",
            "country_hint": "US",
            "segment_hint": "Médical",
            "context_snippet": "300 clinical installations",
            "confidence": "high",
        },
        {
            "name": "Sarcos",
            "country_hint": "US",
            "segment_hint": "Industriel B2B",
            "context_snippet": "expanding globally",
            "confidence": "high",
        },
        {
            "name": "German Bionic",
            "country_hint": "DE",
            "segment_hint": "Industriel B2B",
            "context_snippet": "smart industrial exosuits for logistics",
            "confidence": "high",
        },
    ],
    "distributors_mentioned": [],
})

SEED_URL_1 = "https://exo-market.test/overview"
SEED_URL_2 = "https://exo-market.test/report-2024"
ROBOTS_ALLOW = "User-agent: *\nAllow: /"


def _mock_llm_responses(responses: list[str]):
    """Return an AsyncMock that yields responses in sequence."""
    call_count = [0]

    async def _side_effect(*args, **kwargs):
        idx = call_count[0]
        call_count[0] += 1
        if idx < len(responses):
            return responses[idx]
        return responses[-1]  # repeat last response if more calls than responses

    return AsyncMock(side_effect=_side_effect)


def _write_test_seeds(tmp_path: Path, source_urls: list[str]) -> Path:
    seeds = {
        "source_urls": source_urls,
        "known_actors": [],
    }
    seeds_file = tmp_path / "seeds.json"
    seeds_file.write_text(json.dumps(seeds), encoding="utf-8")
    return seeds_file


# ---------------------------------------------------------------------------
# Test 1: End-to-end mocked pipeline
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_e2e_pipeline_discovers_and_persists(tmp_path):
    """Full pipeline: 2 mocked pages → 3 actors extracted → confirmed persist to files."""
    actors_file = tmp_path / "actors_test.json"
    unconfirmed_file = tmp_path / "unconfirmed_test.json"
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()

    # Mock seeds
    seeds_data = {
        "source_urls": [SEED_URL_1, SEED_URL_2],
        "known_actors": [],
    }

    # Mock LLM: page1 → 3 actors, page2 → confirms Ekso+Sarcos + adds German Bionic
    llm_mock = _mock_llm_responses([EXTRACTION_RESPONSE_PAGE1, EXTRACTION_RESPONSE_PAGE2])

    with respx.mock(assert_all_called=False) as rx:
        # Mock robots.txt for both domains
        rx.get("https://exo-market.test/robots.txt").mock(
            return_value=httpx.Response(200, text=ROBOTS_ALLOW)
        )
        # Mock page fetches
        rx.get(SEED_URL_1).mock(return_value=httpx.Response(200, text=SEED_PAGE_HTML))
        rx.get(SEED_URL_2).mock(return_value=httpx.Response(200, text=SECOND_PAGE_HTML))

        with patch("src.llm._chat_complete", new=llm_mock), \
             patch("src.extractor._chat_complete", new=llm_mock), \
             patch("src.llm._running_cost_usd", 0.0), \
             patch("src.persistence.ACTORS_FILE", actors_file), \
             patch("src.persistence.UNCONFIRMED_FILE", unconfirmed_file), \
             patch("src.persistence.RUNS_DIR", runs_dir), \
             patch("src.persistence.DATA_DIR", tmp_path), \
             patch("src.persistence.load_seeds", return_value=([SEED_URL_1, SEED_URL_2], [])):

            from src.discovery import discover_actors
            from src.normalizer import partition_confirmed
            from src.persistence import save_actors, save_unconfirmed

            # Reset discovery module state (visited URLs cache)
            all_actors, iterations = await discover_actors(
                source_urls=[SEED_URL_1, SEED_URL_2],
                known_actors=[],
                fake_saturate=False,
            )

            confirmed, unconfirmed = partition_confirmed(all_actors)
            save_actors(confirmed)
            save_unconfirmed(unconfirmed)

    # Verify files written
    assert actors_file.exists() or unconfirmed_file.exists(), "At least one output file must exist"

    # Verify actor data — at least Ekso Bionics should be confirmed (seen in both pages)
    confirmed_data = json.loads(actors_file.read_text(encoding="utf-8")) if actors_file.exists() else []
    unconfirmed_data = json.loads(unconfirmed_file.read_text(encoding="utf-8")) if unconfirmed_file.exists() else []
    all_names = {a["canonical_name"] for a in confirmed_data + unconfirmed_data}

    assert "Ekso Bionics" in all_names, f"Ekso Bionics not found in {all_names}"
    assert len(all_names) >= 2, f"Expected at least 2 actors, got {all_names}"

    # Two-source rule: Ekso Bionics appears in both pages → confirmed
    ekso = next((a for a in confirmed_data if a["canonical_name"] == "Ekso Bionics"), None)
    assert ekso is not None, "Ekso Bionics should be confirmed (2+ sources)"


# ---------------------------------------------------------------------------
# Test 2: Idempotency — running pipeline twice yields identical output
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pipeline_idempotency(tmp_path):
    """Running the same mocked pipeline twice produces identical confirmed actors."""
    actors_file = tmp_path / "actors_idempotent.json"
    unconfirmed_file = tmp_path / "unconfirmed_idempotent.json"

    async def _run_pipeline():
        llm_mock = _mock_llm_responses([EXTRACTION_RESPONSE_PAGE1, EXTRACTION_RESPONSE_PAGE2])
        with respx.mock(assert_all_called=False) as rx:
            rx.get("https://exo-market.test/robots.txt").mock(
                return_value=httpx.Response(200, text=ROBOTS_ALLOW)
            )
            rx.get(SEED_URL_1).mock(return_value=httpx.Response(200, text=SEED_PAGE_HTML))
            rx.get(SEED_URL_2).mock(return_value=httpx.Response(200, text=SECOND_PAGE_HTML))

            with patch("src.llm._chat_complete", new=llm_mock), \
                 patch("src.extractor._chat_complete", new=llm_mock), \
                 patch("src.llm._running_cost_usd", 0.0), \
                 patch("src.persistence.ACTORS_FILE", actors_file), \
                 patch("src.persistence.UNCONFIRMED_FILE", unconfirmed_file), \
                 patch("src.persistence.DATA_DIR", tmp_path):

                from src.discovery import discover_actors
                from src.normalizer import partition_confirmed
                from src.persistence import save_actors, save_unconfirmed
                import src.fetcher as fetcher_mod

                # Clear visited cache between runs for idempotency
                fetcher_mod._robots_cache.clear()
                fetcher_mod._domain_semaphores.clear()

                all_actors, _ = await discover_actors(
                    source_urls=[SEED_URL_1, SEED_URL_2],
                    known_actors=[],
                    fake_saturate=False,
                )
                confirmed, unconfirmed = partition_confirmed(all_actors)
                save_actors(confirmed)
                save_unconfirmed(unconfirmed)
                return confirmed

    # Run pipeline twice
    confirmed_run1 = await _run_pipeline()
    confirmed_run2 = await _run_pipeline()

    names_run1 = sorted(a.canonical_name for a in confirmed_run1)
    names_run2 = sorted(a.canonical_name for a in confirmed_run2)

    # Both runs should yield the same confirmed actor names
    assert names_run1 == names_run2, (
        f"Idempotency violated: run1={names_run1} vs run2={names_run2}"
    )


# ---------------------------------------------------------------------------
# Test 3: RunSnapshot schema round-trip
# ---------------------------------------------------------------------------

def test_run_snapshot_schema_roundtrip(tmp_path):
    """RunSnapshot serializes to JSON and deserializes back with all required fields."""
    snapshot = RunSnapshot(
        run_id="test-abc123",
        started_at=datetime(2026, 5, 26, 10, 0, 0),
        finished_at=datetime(2026, 5, 26, 10, 5, 30),
        total_actors_confirmed=12,
        total_actors_unconfirmed=5,
        iterations=3,
        total_cost_usd=0.42,
        airtable_upserted=12,
        errors=[],
        saturation_reached=False,
    )

    # Serialize to JSON
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    latest_file = runs_dir / "latest.json"
    latest_file.write_text(
        json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Deserialize back
    raw = json.loads(latest_file.read_text(encoding="utf-8"))
    loaded = RunSnapshot.model_validate(raw)

    # Verify all required fields
    assert loaded.run_id == "test-abc123"
    assert loaded.total_actors_confirmed == 12
    assert loaded.total_actors_unconfirmed == 5
    assert loaded.iterations == 3
    assert abs(loaded.total_cost_usd - 0.42) < 1e-6
    assert loaded.airtable_upserted == 12
    assert loaded.errors == []
    assert loaded.saturation_reached is False
    assert isinstance(loaded.started_at, datetime)
    assert isinstance(loaded.finished_at, datetime)


def test_run_snapshot_loads_from_fixture(tmp_path):
    """RunSnapshot validates correctly from a realistic JSON fixture."""
    fixture = {
        "run_id": "fixture-001",
        "started_at": "2026-05-26T10:00:00",
        "finished_at": "2026-05-26T10:08:15",
        "total_actors_confirmed": 7,
        "total_actors_unconfirmed": 3,
        "iterations": 4,
        "total_cost_usd": 1.87,
        "airtable_upserted": 7,
        "errors": [],
        "saturation_reached": True,
    }
    snapshot = RunSnapshot.model_validate(fixture)
    assert snapshot.run_id == "fixture-001"
    assert snapshot.saturation_reached is True
    assert snapshot.total_cost_usd > 0

    # Verify round-trip serialization
    d = snapshot.model_dump(mode="json")
    assert isinstance(d["started_at"], str)
    assert d["total_actors_confirmed"] == 7


# ---------------------------------------------------------------------------
# Test 4: Budget exception propagation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_budget_exceeded_raises_on_extraction():
    """BudgetExceededError is raised when running cost exceeds MAX_COST_USD.

    Patches src.extractor._chat_complete directly so the mock is not bypassed
    by any prior test that replaced src.llm._chat_complete with an AsyncMock.
    """
    from src.llm import BudgetExceededError
    from src.extractor import extract_actors_from_text

    async def _raise_budget(*args, **kwargs):
        raise BudgetExceededError("Budget $999 > $0.01")

    with patch("src.extractor._chat_complete", new=_raise_budget):
        with pytest.raises(BudgetExceededError):
            await extract_actors_from_text(
                "Ekso Bionics is a medical exoskeleton company in the US.",
                "https://test.com",
            )


@pytest.mark.asyncio
async def test_budget_guard_stops_discovery_loop():
    """Discovery loop stops early when 90% budget threshold is breached."""
    from src.discovery import discover_actors
    from src.config import settings as real_settings

    llm_mock = AsyncMock(return_value=EXTRACTION_RESPONSE_PAGE1)

    with respx.mock(assert_all_called=False) as rx:
        rx.get("https://exo-market.test/robots.txt").mock(
            return_value=httpx.Response(200, text=ROBOTS_ALLOW)
        )
        rx.get(SEED_URL_1).mock(return_value=httpx.Response(200, text=SEED_PAGE_HTML))

        with patch("src.llm._chat_complete", new=llm_mock), \
             patch("src.extractor._chat_complete", new=llm_mock), \
             patch("src.llm._running_cost_usd", 4.6), \
             patch("src.llm.settings") as mock_settings:
            mock_settings.max_cost_usd = 5.0

            # Also patch config settings used in discovery
            with patch("src.discovery.settings") as disc_settings:
                disc_settings.max_cost_usd = 5.0
                disc_settings.max_iterations = 8
                disc_settings.saturation_threshold = 0.05

                import src.fetcher as fetcher_mod
                fetcher_mod._robots_cache.clear()
                fetcher_mod._domain_semaphores.clear()

                actors, iterations = await discover_actors(
                    source_urls=[SEED_URL_1],
                    known_actors=[],
                    fake_saturate=False,
                )

    # Budget guard should have stopped the loop at iteration 1 (90% breach)
    assert iterations <= 2, f"Expected early stop due to budget, but ran {iterations} iterations"


# ---------------------------------------------------------------------------
# Test 5: Mocked Airtable upsert (dry-run mode)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_airtable_sync_dry_run():
    """sync_to_airtable in dry-run mode returns count without making real API calls."""
    from src.airtable_sync import sync_to_airtable

    actors = [
        Actor(
            canonical_name="Ekso Bionics",
            country="US",
            sources=[
                SourceRef(url="https://a.com", snippet="s1"),
                SourceRef(url="https://b.com", snippet="s2"),
            ],
        ),
        Actor(
            canonical_name="Sarcos",
            country="US",
            sources=[
                SourceRef(url="https://c.com", snippet="s3"),
                SourceRef(url="https://d.com", snippet="s4"),
            ],
        ),
    ]

    result = await sync_to_airtable(actors, dry_run=True)
    assert result == 2, f"Expected 2 upserted in dry-run, got {result}"


# ---------------------------------------------------------------------------
# Test 6: fake_saturate mode produces deterministic output
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fake_saturate_mode_is_deterministic(tmp_path):
    """--fake-saturate mode produces consistent actor output without LLM or HTTP."""
    from src.discovery import discover_actors

    actors1, iterations1 = await discover_actors(
        source_urls=[SEED_URL_1, SEED_URL_2],
        known_actors=[],
        fake_saturate=True,
    )

    actors2, iterations2 = await discover_actors(
        source_urls=[SEED_URL_1, SEED_URL_2],
        known_actors=[],
        fake_saturate=True,
    )

    names1 = sorted(a.canonical_name for a in actors1)
    names2 = sorted(a.canonical_name for a in actors2)

    assert names1 == names2, "fake_saturate mode must be deterministic"
    assert iterations1 == iterations2


# ---------------------------------------------------------------------------
# Test 7: Actor two-source rule enforcement
# ---------------------------------------------------------------------------

def test_partition_confirmed_two_source_rule():
    """partition_confirmed correctly splits actors by two-source rule."""
    from src.normalizer import partition_confirmed

    one_source = Actor(
        canonical_name="SingleSource Co",
        sources=[SourceRef(url="https://one.com", snippet="mention")],
    )
    two_sources = Actor(
        canonical_name="TwoSource Corp",
        sources=[
            SourceRef(url="https://one.com", snippet="first"),
            SourceRef(url="https://two.com", snippet="second"),
        ],
    )
    no_sources = Actor(canonical_name="NoSource Inc")

    confirmed, unconfirmed = partition_confirmed([one_source, two_sources, no_sources])

    assert len(confirmed) == 1
    assert confirmed[0].canonical_name == "TwoSource Corp"
    assert len(unconfirmed) == 2
    assert {a.canonical_name for a in unconfirmed} == {"SingleSource Co", "NoSource Inc"}
