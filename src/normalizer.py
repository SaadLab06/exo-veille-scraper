"""Normalize and dedup actor mentions against the master actor list."""
from __future__ import annotations

import json
import re
import structlog
from rapidfuzz import fuzz

from src.models import Actor, ActorMention, SourceRef
from src.llm import _chat_complete, BudgetExceededError
from src.prompts import DISAMBIGUATION_SYSTEM_PROMPT, format_disambiguation_prompt

log = structlog.get_logger(__name__)

# Suffixes to strip before fuzzy matching
_SUFFIXES = re.compile(
    r'\b(SE|Inc\.?|Ltd\.?|GmbH|S\.A\.?|Co\.?|Corp\.?|LLC|AG|BV|NV|SRL|SAS|SL|PLC|AB)\b',
    re.IGNORECASE,
)

FUZZY_CONFIRM_THRESHOLD = 88
FUZZY_AMBIGUOUS_LOW = 78
FUZZY_AMBIGUOUS_HIGH = 87


def _normalize_key(name: str) -> str:
    """Create a match key: lowercase, strip suffixes, collapse whitespace."""
    key = name.lower()
    key = _SUFFIXES.sub("", key)
    key = re.sub(r'[^\w\s]', ' ', key)
    key = re.sub(r'\s+', ' ', key).strip()
    return key


def _best_match(name: str, actors: list[Actor]) -> tuple[Actor | None, float]:
    """Find the best fuzzy match for name in actors list."""
    key = _normalize_key(name)
    best_actor = None
    best_score = 0.0
    for actor in actors:
        candidate_key = _normalize_key(actor.canonical_name)
        score = fuzz.token_sort_ratio(key, candidate_key)
        if score > best_score:
            best_score = score
            best_actor = actor
        # Also check aliases
        for alias in actor.aliases:
            alias_key = _normalize_key(alias)
            score = fuzz.token_sort_ratio(key, alias_key)
            if score > best_score:
                best_score = score
                best_actor = actor
    return best_actor, best_score


async def _llm_disambiguate(name_a: str, name_b: str) -> bool:
    """Ask LLM if name_a and name_b refer to the same company. Returns True if same."""
    try:
        raw = await _chat_complete(
            messages=[
                {"role": "system", "content": DISAMBIGUATION_SYSTEM_PROMPT},
                {"role": "user", "content": format_disambiguation_prompt(name_a, name_b)},
            ],
            response_format={"type": "json_object"},
            temperature=0.0,
        )
        data = json.loads(raw)
        return bool(data.get("same_company", False))
    except BudgetExceededError:
        raise
    except Exception as e:
        log.warning("disambiguation_error", name_a=name_a, name_b=name_b, error=str(e))
        return False


async def merge_mention(
    mention: ActorMention,
    actors: list[Actor],
    source_url: str,
) -> tuple[Actor, bool]:
    """Merge a mention into actors list (in-place update or new actor).

    Returns (actor, is_new) where is_new=True means a new actor was created.
    """
    best_actor, score = _best_match(mention.name, actors)

    source_ref = SourceRef(
        url=source_url,
        snippet=mention.context_snippet,
    )

    if best_actor is not None and score >= FUZZY_CONFIRM_THRESHOLD:
        # Clear match — merge into existing actor
        if source_url not in [s.url for s in best_actor.sources]:
            best_actor.sources.append(source_ref)
        if mention.name not in best_actor.aliases and mention.name != best_actor.canonical_name:
            best_actor.aliases.append(mention.name)
        _update_confidence(best_actor)
        return best_actor, False

    if best_actor is not None and FUZZY_AMBIGUOUS_LOW <= score <= FUZZY_AMBIGUOUS_HIGH:
        # Borderline — ask LLM
        try:
            same = await _llm_disambiguate(mention.name, best_actor.canonical_name)
        except BudgetExceededError:
            same = False
        if same:
            if source_url not in [s.url for s in best_actor.sources]:
                best_actor.sources.append(source_ref)
            if mention.name not in best_actor.aliases:
                best_actor.aliases.append(mention.name)
            _update_confidence(best_actor)
            return best_actor, False

    # New actor
    segment = _map_segment(mention.segment_hint)
    new_actor = Actor(
        canonical_name=mention.name,
        country=mention.country_hint,
        segments=[segment] if segment else [],
        sources=[source_ref],
        confidence_score=0.1 if mention.confidence == "low" else 0.3,
    )
    actors.append(new_actor)
    log.info("new_actor_discovered", name=mention.name, source=source_url)
    return new_actor, True


def _update_confidence(actor: Actor) -> None:
    """Confidence grows with number of independent sources."""
    n = len(actor.sources)
    actor.confidence_score = min(1.0, 0.2 * n)


def _map_segment(hint: str | None) -> str | None:
    valid = {"Grand public", "Passif lombaire", "Industriel B2B", "Médical"}
    if hint in valid:
        return hint
    return None


def partition_confirmed(actors: list[Actor]) -> tuple[list[Actor], list[Actor]]:
    """Split actors into (confirmed, unconfirmed) based on two-source rule."""
    confirmed = [a for a in actors if len(a.sources) >= 2]
    unconfirmed = [a for a in actors if len(a.sources) < 2]
    return confirmed, unconfirmed
