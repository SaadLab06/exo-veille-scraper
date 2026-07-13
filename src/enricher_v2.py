"""Enricher v2 — improved official-site finder + DuckDuckGo search + crawl4ai platform detection.

Replaces the Google-HTML-scraping path (blocked) with:
- DuckDuckGo HTML for search results (no aggressive blocking)
- DeepSeek for direct knowledge of brand official sites
- crawl4ai-service VPS for accurate e-commerce platform detection
- Rich-context FR distributor verdicts (brand + country + segment + official site)
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Optional
from urllib.parse import quote_plus, urlparse

import httpx
import structlog
from selectolax.parser import HTMLParser

from src.config import settings
from src.llm import _check_budget, _chat_complete
from src.models import Actor, FrDistributorVerdict, SocialUrls

log = structlog.get_logger()

CRAWL4AI_BASE = "http://72.60.213.19:8000"
DUCKDUCKGO_HTML_URL = "https://html.duckduckgo.com/html/"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}


# ============== DuckDuckGo search (replaces Google HTML) ==============

async def search_duckduckgo(query: str, num_results: int = 8) -> list[dict]:
    """Return a list of {title, snippet, url} from DuckDuckGo HTML search."""
    async with httpx.AsyncClient(timeout=20.0, headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        try:
            r = await client.post(DUCKDUCKGO_HTML_URL, data={"q": query})
            html = r.text
        except Exception as e:
            log.warning("duckduckgo_search_failed", query=query, error=str(e))
            return []

    tree = HTMLParser(html)
    results = []
    for node in tree.css("div.result"):
        title_node = node.css_first("a.result__a")
        snippet_node = node.css_first("a.result__snippet")
        if not title_node:
            continue
        url = title_node.attributes.get("href", "") or ""
        title = title_node.text(strip=True)
        snippet = snippet_node.text(strip=True) if snippet_node else ""
        if url:
            # DuckDuckGo wraps result links in /l/?uddg=... — unwrap if needed
            if "uddg=" in url:
                m = re.search(r"uddg=([^&]+)", url)
                if m:
                    from urllib.parse import unquote
                    url = unquote(m.group(1))
            results.append({"title": title, "snippet": snippet, "url": url})
            if len(results) >= num_results:
                break
    log.info("duckduckgo_search_done", query=query, count=len(results))
    return results


def _format_search_results(results: list[dict]) -> str:
    """Format search results for inclusion in an LLM prompt."""
    if not results:
        return "(no results)"
    return "\n".join(
        f"- {r['title']}: {r['snippet']} ({r['url']})" for r in results
    )


# ============== Find official site ==============

_FIND_SITE_PROMPT = """You are identifying the official website URL of an exoskeleton brand.
Use your knowledge AND the search results provided.

Return JSON only with exactly this shape:
{"official_site": "https://...", "confidence": "high|medium|low", "reasoning": "..."}

If you cannot determine the official site, return: {"official_site": null, "confidence": "low", "reasoning": "..."}

Rules:
- Prefer the canonical .com / brand domain over Wikipedia / news / aggregator URLs.
- Strip trailing slashes and query strings.
- Do not invent URLs — only return ones supported by the search results or strong prior knowledge.
"""


async def find_official_site(brand_name: str, country: str | None = None, segment_hint: str | None = None) -> tuple[Optional[str], str]:
    """Find the canonical official site URL for a brand. Returns (url, confidence)."""
    _check_budget()

    query = f"{brand_name} exoskeleton official website"
    if country:
        query += f" {country}"

    results = await search_duckduckgo(query, num_results=6)
    search_block = _format_search_results(results)

    context = f"Brand: {brand_name}"
    if country:
        context += f"\nCountry: {country}"
    if segment_hint:
        context += f"\nSegment: {segment_hint}"

    user_content = (
        f"{context}\n\n"
        f"Search results:\n{search_block}\n\n"
        "Identify the official website. Return JSON only."
    )

    try:
        raw = await _chat_complete(
            messages=[
                {"role": "system", "content": _FIND_SITE_PROMPT},
                {"role": "user", "content": user_content},
            ],
            temperature=0.0,
            thinking=False,
        )
    except Exception as e:
        log.warning("find_official_site_llm_error", brand=brand_name, error=str(e))
        return None, "low"

    # Parse JSON
    try:
        clean = raw.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        data = json.loads(clean)
        url = data.get("official_site")
        confidence = data.get("confidence", "low")
        if url:
            # Quick verify: HTTP HEAD/GET. If 404/timeout, return None.
            verified = await _verify_url(url)
            if not verified:
                log.info("official_site_unverified", brand=brand_name, candidate=url)
                return None, "low"
        log.info("official_site_found", brand=brand_name, url=url, confidence=confidence)
        return url, confidence
    except Exception as e:
        log.warning("find_official_site_parse_error", brand=brand_name, error=str(e), raw=raw[:200])
        return None, "low"


async def _verify_url(url: str) -> bool:
    """Verify URL is reachable. Returns True if response is 2xx/3xx."""
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=DEFAULT_HEADERS, follow_redirects=True) as client:
            r = await client.get(url)
            return 200 <= r.status_code < 400
    except Exception:
        return False


# ============== crawl4ai platform detection ==============

async def detect_platform_crawl4ai(url: str) -> tuple[Optional[str], float]:
    """Call crawl4ai-service VPS /detect-platform. Returns (platform, confidence) or (None, 0)."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(f"{CRAWL4AI_BASE}/detect-platform", json={"url": url})
            data = r.json()
            if data.get("status") == "success":
                platform = data.get("platform")
                confidence = data.get("confidence", 0)
                log.info("crawl4ai_platform", url=url, platform=platform, confidence=confidence)
                return platform, confidence
    except Exception as e:
        log.warning("crawl4ai_platform_failed", url=url, error=str(e))
    return None, 0.0


def _map_platform_to_acteurs(platform: str | None) -> str:
    """Map crawl4ai platform names to PRD §5.7 'Plateforme e-commerce' values."""
    if not platform:
        return "pas de boutique"
    p = platform.lower()
    if "shopify" in p:
        return "Shopify"
    if "woo" in p:
        return "WooCommerce"
    if p in ("magento", "nextjs", "custom", "unknown"):
        return "site custom"
    return "site custom"


# ============== Enhanced FR distributor ==============

_FR_DISTRIBUTOR_V2_PROMPT = """You are a market analyst determining if an exoskeleton brand has French distribution.

Use:
- Your general knowledge of the exoskeleton market
- Provided context (brand, country, segment, official site)
- Provided search results from DuckDuckGo

Return JSON only with exactly this shape:
{
  "status": "Oui" | "Non" | "À vérifier",
  "distributor_name": "..." | null,
  "reasoning": "..."
}

Rules:
- "Oui" = clear evidence of a French distributor, reseller, or local subsidiary. Include the distributor's name.
- "Non" = no evidence of French distribution despite reasonable signals (brand has international presence, French market visibility expected).
- "À vérifier" = unclear, conflicting, or insufficient data.
- The brand's COUNTRY OF ORIGIN being France does NOT mean "Oui" — France-based brands distribute themselves; only flag "Oui" if there's a SEPARATE distributor entity.
- Be willing to commit to "Oui" or "Non" — overuse of "À vérifier" is a failure mode.
- If you recognize the brand from your training data and have high confidence about FR distribution status, use that knowledge.
"""


async def detect_fr_distributor_v2(
    brand_name: str,
    country: str | None = None,
    segment: list | None = None,
    official_site: str | None = None,
) -> FrDistributorVerdict:
    """Enhanced FR distributor verdict using DuckDuckGo + rich context."""
    _check_budget()

    # Native French brands (e.g., Wandercraft, Exhauss) — short-circuit: they are themselves the FR presence
    if country and country.lower() in ("france", "fr"):
        return FrDistributorVerdict(
            status="Oui",
            distributor_name=brand_name + " (entité française)",
            reasoning=f"{brand_name} is a French-origin brand — direct French market presence.",
        )

    query = f"{brand_name} distributeur France OR {brand_name} France revendeur OR {brand_name} France"
    results = await search_duckduckgo(query, num_results=8)
    search_block = _format_search_results(results)

    context_lines = [f"Brand: {brand_name}"]
    if country:
        context_lines.append(f"Country of origin: {country}")
    if segment:
        context_lines.append(f"Segment: {', '.join(segment)}")
    if official_site:
        context_lines.append(f"Official site: {official_site}")
    context = "\n".join(context_lines)

    user_content = (
        f"{context}\n\n"
        f"Search query: {query}\n\n"
        f"Search results:\n{search_block}\n\n"
        "Determine French distributor status. Return JSON only."
    )

    try:
        raw = await _chat_complete(
            messages=[
                {"role": "system", "content": _FR_DISTRIBUTOR_V2_PROMPT},
                {"role": "user", "content": user_content},
            ],
            temperature=0.0,
            thinking=True,
        )
    except Exception as e:
        log.warning("fr_distributor_v2_error", brand=brand_name, error=str(e))
        return FrDistributorVerdict(status="À vérifier", distributor_name=None, reasoning=f"LLM error: {e}")

    try:
        clean = raw.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        data = json.loads(clean)
        status = data.get("status", "À vérifier")
        if status not in ("Oui", "Non", "À vérifier"):
            status = "À vérifier"
        verdict = FrDistributorVerdict(
            status=status,
            distributor_name=data.get("distributor_name") or None,
            reasoning=data.get("reasoning", ""),
        )
        log.info("fr_distributor_v2_verdict", brand=brand_name, status=verdict.status, distributor=verdict.distributor_name)
        return verdict
    except Exception as e:
        log.warning("fr_distributor_v2_parse_error", brand=brand_name, error=str(e), raw=raw[:200])
        return FrDistributorVerdict(status="À vérifier", distributor_name=None, reasoning=f"Parse error: {e}")


# ============== Full v2 enrichment pipeline ==============

async def enrich_actor_v2(actor: Actor) -> Actor:
    """Full enrichment for a single actor: find site, detect platform, parse socials, FR distributor verdict."""
    # 1. Find official site if missing
    if not actor.official_site:
        url, conf = await find_official_site(actor.canonical_name, actor.country, ",".join(actor.segments) if actor.segments else None)
        if url:
            try:
                actor.official_site = url
            except Exception:
                # Pydantic HttpUrl may reject if URL is malformed — fall back
                log.warning("official_site_assign_failed", brand=actor.canonical_name, url=url)

    # 2. If we have a site, detect platform + parse socials
    if actor.official_site:
        site_url = str(actor.official_site)
        # Platform detection via crawl4ai
        platform, _conf = await detect_platform_crawl4ai(site_url)
        actor.ecommerce_platform = _map_platform_to_acteurs(platform)

        # Fetch HTML for social URLs
        try:
            from src.fetcher import fetch_and_clean
            text, status = await fetch_and_clean(site_url)
            if status == 200 and text:
                # Need the raw HTML for social parsing, not cleaned text
                async with httpx.AsyncClient(timeout=20.0, headers=DEFAULT_HEADERS, follow_redirects=True) as client:
                    r = await client.get(site_url)
                    raw_html = r.text if r.status_code == 200 else ""
                if raw_html:
                    from src.enricher import parse_social_urls
                    socials = parse_social_urls(raw_html, base_url=site_url)
                    actor.social = socials
        except Exception as e:
            log.warning("socials_parse_failed", brand=actor.canonical_name, error=str(e))

    # 3. FR distributor verdict (always run)
    verdict = await detect_fr_distributor_v2(
        brand_name=actor.canonical_name,
        country=actor.country,
        segment=actor.segments,
        official_site=str(actor.official_site) if actor.official_site else None,
    )
    actor.fr_distributor_status = verdict.status
    actor.fr_distributor_name = verdict.distributor_name
    if verdict.reasoning:
        # Append reasoning to notes
        existing = (actor.notes or "").strip()
        sep = " | " if existing else ""
        actor.notes = f"{existing}{sep}FR: {verdict.reasoning[:200]}"

    return actor


async def enrich_actors_v2(actors: list[Actor]) -> list[Actor]:
    """Batch v2 enrichment with throttling."""
    enriched = []
    for i, actor in enumerate(actors, start=1):
        log.info("enrich_v2_actor_start", index=i, total=len(actors), name=actor.canonical_name)
        try:
            enriched_actor = await enrich_actor_v2(actor)
            enriched.append(enriched_actor)
        except Exception as e:
            log.error("enrich_v2_actor_failed", name=actor.canonical_name, error=str(e))
            enriched.append(actor)
        # Small throttle to be polite to DuckDuckGo/LLM
        await asyncio.sleep(0.3)
    return enriched
