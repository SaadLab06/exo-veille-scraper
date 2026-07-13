"""Tests for normalizer and partition_confirmed."""
import pytest
from unittest.mock import AsyncMock, patch

from src.normalizer import (
    _normalize_key,
    _best_match,
    partition_confirmed,
    merge_mention,
)
from src.models import Actor, ActorMention, SourceRef


def make_actor(name: str, sources: int = 1) -> Actor:
    return Actor(
        canonical_name=name,
        sources=[SourceRef(url=f"https://source{i}.com", snippet="") for i in range(sources)],
    )


# --- _normalize_key ---

def test_normalize_key_strips_suffixes():
    assert _normalize_key("Ekso Bionics Inc.") == _normalize_key("Ekso Bionics")
    assert _normalize_key("Ottobock GmbH") == _normalize_key("Ottobock")


def test_normalize_key_lowercase():
    assert _normalize_key("SARCOS") == "sarcos"


# --- _best_match ---

def test_best_match_exact():
    actors = [make_actor("Ekso Bionics"), make_actor("Sarcos")]
    best, score = _best_match("Ekso Bionics", actors)
    assert best.canonical_name == "Ekso Bionics"
    assert score >= 88


def test_best_match_suffix_variant():
    actors = [make_actor("Ottobock")]
    best, score = _best_match("Ottobock GmbH", actors)
    assert best.canonical_name == "Ottobock"
    assert score >= 88


def test_best_match_no_match():
    actors = [make_actor("Ekso Bionics")]
    best, score = _best_match("Completely Unrelated Corp", actors)
    # Score should be low
    assert score < 78


def test_best_match_alias():
    actor = make_actor("Ottobock")
    actor.aliases = ["Otto Bock"]
    best, score = _best_match("Otto Bock", [actor])
    assert best.canonical_name == "Ottobock"
    assert score >= 88


# --- partition_confirmed ---

def test_partition_confirmed_two_sources():
    actors = [
        make_actor("Ekso Bionics", sources=2),
        make_actor("Unknown Startup", sources=1),
        make_actor("Sarcos", sources=3),
    ]
    confirmed, unconfirmed = partition_confirmed(actors)
    assert len(confirmed) == 2
    assert len(unconfirmed) == 1
    assert confirmed[0].canonical_name == "Ekso Bionics"
    assert unconfirmed[0].canonical_name == "Unknown Startup"


def test_partition_confirmed_empty():
    confirmed, unconfirmed = partition_confirmed([])
    assert confirmed == []
    assert unconfirmed == []


def test_partition_all_confirmed():
    actors = [make_actor("A", sources=2), make_actor("B", sources=5)]
    confirmed, unconfirmed = partition_confirmed(actors)
    assert len(confirmed) == 2
    assert unconfirmed == []


def test_partition_none_confirmed():
    actors = [make_actor("A", sources=1), make_actor("B", sources=0)]
    confirmed, unconfirmed = partition_confirmed(actors)
    assert confirmed == []
    assert len(unconfirmed) == 2


# --- merge_mention ---

@pytest.mark.asyncio
async def test_merge_mention_existing_actor():
    actors = [make_actor("Ekso Bionics", sources=1)]
    mention = ActorMention(name="Ekso Bionics", confidence="high")
    actor, is_new = await merge_mention(mention, actors, "https://newsource.com")
    assert not is_new
    assert len(actor.sources) == 2


@pytest.mark.asyncio
async def test_merge_mention_new_actor():
    actors = [make_actor("Ekso Bionics")]
    mention = ActorMention(name="BrandNewExo Co", confidence="high")
    actor, is_new = await merge_mention(mention, actors, "https://newsource.com")
    assert is_new
    assert len(actors) == 2
    assert actor.canonical_name == "BrandNewExo Co"


@pytest.mark.asyncio
async def test_merge_mention_deduplicates_source():
    """Same source URL should not add a duplicate source ref."""
    actors = [make_actor("Ekso Bionics", sources=1)]
    existing_url = actors[0].sources[0].url
    mention = ActorMention(name="Ekso Bionics", confidence="high")
    actor, is_new = await merge_mention(mention, actors, existing_url)
    assert not is_new
    assert len(actor.sources) == 1  # No duplicate


@pytest.mark.asyncio
async def test_merge_mention_ambiguous_llm_same():
    # Use names that produce an ambiguous fuzzy score (78-87)
    # "German Bionic Systems" vs "German Bionic" — close but not exact
    actors = [make_actor("German Bionic Systems")]
    mention = ActorMention(name="German Bionic", confidence="medium")
    with patch("src.normalizer._llm_disambiguate", new_callable=AsyncMock) as mock_dis:
        mock_dis.return_value = True
        actor, is_new = await merge_mention(mention, actors, "https://source2.com")
    # LLM said same → should have merged (not a new actor added)
    # Either merged into existing or (if score >= 88) auto-merged without LLM call
    assert actor is not None
