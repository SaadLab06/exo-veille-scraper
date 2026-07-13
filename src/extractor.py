"""LLM-based actor extraction from page text."""
from __future__ import annotations

import json
import structlog

from src.llm import _chat_complete, BudgetExceededError
from src.models import ActorMention
from src.prompts import EXTRACTION_SYSTEM_PROMPT, format_extraction_user_prompt

log = structlog.get_logger(__name__)

MAX_PAGE_CHARS = 50_000


def _parse_extraction_response(raw: str, source_url: str) -> list[ActorMention]:
    """Parse LLM JSON response into ActorMention list. Tolerates malformed JSON."""
    if not raw or not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Try to extract JSON block from response
        import re
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
            except json.JSONDecodeError:
                log.warning("extraction_json_parse_failed", source_url=source_url, raw_preview=raw[:200])
                return []
        else:
            log.warning("extraction_no_json_found", source_url=source_url)
            return []

    actors_raw = data.get("actors", [])
    if not isinstance(actors_raw, list):
        return []

    mentions = []
    for item in actors_raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "").strip()
        if not name:
            continue
        try:
            mention = ActorMention(
                name=name,
                country_hint=item.get("country_hint"),
                segment_hint=item.get("segment_hint"),
                context_snippet=item.get("context_snippet", "")[:200],
                confidence=item.get("confidence", "medium"),
                source_url=source_url,
            )
            mentions.append(mention)
        except Exception as e:
            log.warning("mention_validation_error", name=name, error=str(e))
    return mentions


async def extract_actors_from_text(page_text: str, source_url: str) -> list[ActorMention]:
    """Extract actor mentions from page text using DeepSeek."""
    if not page_text or len(page_text.strip()) < 50:
        return []

    truncated = page_text[:MAX_PAGE_CHARS]

    try:
        raw = await _chat_complete(
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": format_extraction_user_prompt(truncated, source_url)},
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
        )
        mentions = _parse_extraction_response(raw, source_url)
        log.info("extraction_complete", url=source_url, actor_count=len(mentions))
        return mentions
    except BudgetExceededError:
        raise
    except Exception as e:
        log.error("extraction_error", url=source_url, error=str(e))
        return []
