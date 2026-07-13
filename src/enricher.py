"""Deterministic HTML enrichment + LLM-based FR distributor detection."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

import httpx
import structlog
from selectolax.parser import HTMLParser

from src.models import Actor, EcommercePlatform, FrDistributorVerdict, SocialUrls
from src.llm import _chat_complete, _check_budget
from src.config import settings

log = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Phase 8 — Ecommerce platform detection (deterministic, no LLM)
# ---------------------------------------------------------------------------

_SHOPIFY_SIGNALS = [
    "cdn.shopify.com",
    "/cart.js",
    "Shopify.theme",
    "shopify-section",
    "window.Shopify",
]

_WOOCOMMERCE_SIGNALS = [
    "wp-content/plugins/woocommerce",
    "woocommerce",
    "wp-content/",
]

_WOOCOMMERCE_META_GENERATOR = re.compile(r"WooCommerce", re.IGNORECASE)
_SHOPIFY_META_GENERATOR = re.compile(r"Shopify", re.IGNORECASE)


def detect_ecommerce_platform(html: str) -> EcommercePlatform:
    """Deterministically detect the ecommerce platform from raw HTML.

    Checks in priority order: Shopify → WooCommerce → site custom → pas de boutique.
    Returns one of the four EcommercePlatform literals.
    """
    lower = html.lower()

    # Check <meta name="generator"> first — most reliable signal
    try:
        tree = HTMLParser(html)
        for meta in tree.css('meta[name="generator"]'):
            content = meta.attributes.get("content", "")
            if _SHOPIFY_META_GENERATOR.search(content):
                log.debug("ecommerce_detected", platform="Shopify", via="meta_generator")
                return "Shopify"
            if _WOOCOMMERCE_META_GENERATOR.search(content):
                log.debug("ecommerce_detected", platform="WooCommerce", via="meta_generator")
                return "WooCommerce"
    except Exception:
        pass

    # Shopify signals in raw HTML
    for signal in _SHOPIFY_SIGNALS:
        if signal.lower() in lower:
            log.debug("ecommerce_detected", platform="Shopify", via="signal", signal=signal)
            return "Shopify"

    # WooCommerce signals — check wp-content/plugins/woocommerce first (specific),
    # then generic wp-content (which could be plain WordPress = site custom)
    if "wp-content/plugins/woocommerce" in lower or "woocommerce" in lower:
        log.debug("ecommerce_detected", platform="WooCommerce", via="signal")
        return "WooCommerce"

    # Plain WordPress without WooCommerce = site custom (has a store, just not WC)
    if "wp-content/" in lower:
        log.debug("ecommerce_detected", platform="site custom", via="wp_content")
        return "site custom"

    # No known platform signals found
    return "pas de boutique"


# ---------------------------------------------------------------------------
# Phase 10 — Social URL parsing (deterministic, no LLM)
# ---------------------------------------------------------------------------

_SOCIAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "linkedin": re.compile(r"https?://(?:www\.)?linkedin\.com/(?:company|in)/[^\s\"'>]+", re.IGNORECASE),
    "instagram": re.compile(r"https?://(?:www\.)?instagram\.com/[^\s\"'>]+", re.IGNORECASE),
    "youtube": re.compile(r"https?://(?:www\.)?youtube\.com/(?:c/|channel/|user/|@)[^\s\"'>]+", re.IGNORECASE),
    "twitter": re.compile(
        r"https?://(?:www\.)?(?:twitter\.com|x\.com)/[^\s\"'>]+", re.IGNORECASE
    ),
}

# Patterns that indicate tracking/ad pixels rather than real profile links
_NOISE_PATTERNS = re.compile(
    r"(intent/tweet|share\?|sharer|oauth|login|signup|status/\d|/home$|/search\?|ads\.|analytics)",
    re.IGNORECASE,
)


def _clean_social_url(url: str) -> str:
    """Strip trailing punctuation and query strings from a matched URL."""
    url = url.rstrip(".,;)/\"'")
    # Remove query string for cleaner storage
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl()


def _extract_social_from_section(tree: HTMLParser, selector: str) -> dict[str, str]:
    """Extract social links from a specific HTML section."""
    results: dict[str, str] = {}
    try:
        sections = tree.css(selector)
        for section in sections:
            html_chunk = section.html or ""
            for platform, pattern in _SOCIAL_PATTERNS.items():
                if platform in results:
                    continue
                match = pattern.search(html_chunk)
                if match:
                    url = _clean_social_url(match.group(0))
                    if not _NOISE_PATTERNS.search(url):
                        results[platform] = url
    except Exception:
        pass
    return results


def parse_social_urls(html: str, base_url: str = "") -> SocialUrls:
    """Parse footer/header of HTML for first match of each social platform.

    Priority: footer > header > full page.
    Returns a SocialUrls Pydantic instance.
    """
    found: dict[str, str] = {}

    try:
        tree = HTMLParser(html)
    except Exception as e:
        log.warning("social_parse_error", error=str(e))
        return SocialUrls()

    # Search footer first, then header, then full HTML
    for selector in ("footer", "header", "body"):
        if len(found) == 4:
            break
        partial = _extract_social_from_section(tree, selector)
        for platform, url in partial.items():
            if platform not in found:
                found[platform] = url

    if found:
        log.debug("social_urls_found", count=len(found), platforms=list(found.keys()))

    return SocialUrls(
        linkedin=found.get("linkedin"),
        instagram=found.get("instagram"),
        youtube=found.get("youtube"),
        twitter=found.get("twitter"),
    )


# ---------------------------------------------------------------------------
# Convenience: enrich an Actor in-place from raw HTML
# ---------------------------------------------------------------------------

def enrich_actor_from_html(actor: Actor, html: str, base_url: str = "") -> Actor:
    """Run deterministic enrichment (ecommerce + social) on an Actor from its HTML.

    Returns the same actor instance with updated fields.
    """
    actor.ecommerce_platform = detect_ecommerce_platform(html)
    actor.social = parse_social_urls(html, base_url=base_url)
    return actor


# ---------------------------------------------------------------------------
# Phase 9 — FR distributor detection (LLM thinking-mode)
# ---------------------------------------------------------------------------

_SERPAPI_ENDPOINT = "https://serpapi.com/search"
_GOOGLE_SEARCH_URL = "https://www.google.com/search"

_FR_DISTRIBUTOR_SYSTEM_PROMPT = (
    "You are an expert in the exoskeleton market. "
    "Think step by step before responding. "
    "Analyze the search results provided and determine whether this exoskeleton brand "
    "has a French distributor or reseller. "
    "Return a JSON object with exactly these keys: "
    '"status" (one of: "Oui", "Non", "À vérifier"), '
    '"distributor_name" (string or null), '
    '"reasoning" (brief explanation in French). '
    "Only respond with valid JSON, no markdown."
)


async def _search_serpapi(query: str, api_key: str, num_results: int = 5) -> str:
    """Query SerpAPI and return concatenated snippets of top results."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            _SERPAPI_ENDPOINT,
            params={"q": query, "api_key": api_key, "num": num_results, "hl": "fr", "gl": "fr"},
        )
        resp.raise_for_status()
        data = resp.json()

    snippets = []
    for result in data.get("organic_results", [])[:num_results]:
        title = result.get("title", "")
        snippet = result.get("snippet", "")
        link = result.get("link", "")
        snippets.append(f"- {title}: {snippet} ({link})")

    return "\n".join(snippets) if snippets else "No results found."


async def _search_google_html(query: str, num_results: int = 5) -> str:
    """Fallback: raw Google HTML search. Best-effort snippet extraction."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "fr-FR,fr;q=0.9",
    }
    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        try:
            resp = await client.get(
                _GOOGLE_SEARCH_URL,
                params={"q": query, "num": num_results, "hl": "fr", "gl": "fr"},
            )
            html = resp.text
        except Exception as e:
            log.warning("google_html_search_failed", query=query, error=str(e))
            return "Search unavailable."

    # Extract visible text snippets from Google result divs
    try:
        tree = HTMLParser(html)
        snippets = []
        for node in tree.css("div.BNeawe, span.st, div[data-sncf]"):
            text = node.text(strip=True)
            if text and len(text) > 30:
                snippets.append(f"- {text}")
                if len(snippets) >= num_results:
                    break
        return "\n".join(snippets) if snippets else "No snippets extracted."
    except Exception:
        return "Failed to parse search results."


async def detect_fr_distributor(brand_name: str) -> FrDistributorVerdict:
    """Detect if a brand has a French distributor using LLM thinking-mode.

    Queries SerpAPI if SERPAPI_KEY is set, else falls back to raw Google HTML.
    Uses budget guard — raises BudgetExceededError if budget is exhausted.
    Returns a FrDistributorVerdict Pydantic instance.
    """
    _check_budget()

    query = f"{brand_name} distributeur France OR {brand_name} France revendeur"
    log.info("fr_distributor_search", brand=brand_name, query=query)

    # Gather search snippets
    if settings.serpapi_key:
        snippets = await _search_serpapi(query, settings.serpapi_key)
        search_source = "serpapi"
    else:
        snippets = await _search_google_html(query)
        search_source = "google_html"

    log.debug("fr_distributor_snippets", brand=brand_name, source=search_source, snippet_count=snippets.count("\n") + 1)

    user_content = (
        f"Brand: {brand_name}\n"
        f"Search query: {query}\n\n"
        f"Search results:\n{snippets}\n\n"
        "Based on these results, does this brand have a French distributor or reseller? "
        "Return JSON only."
    )

    raw = await _chat_complete(
        messages=[
            {"role": "system", "content": _FR_DISTRIBUTOR_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        temperature=0.0,
        thinking=True,
    )

    # Parse LLM response
    try:
        # Strip markdown code fences if present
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
        log.info("fr_distributor_verdict", brand=brand_name, status=verdict.status, distributor=verdict.distributor_name)
        return verdict
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        log.warning("fr_distributor_parse_error", brand=brand_name, error=str(e), raw=raw[:200])
        return FrDistributorVerdict(
            status="À vérifier",
            distributor_name=None,
            reasoning=f"Parse error: {e}. Raw: {raw[:100]}",
        )


async def enrich_actors(actors: list) -> list:
    """Batch enrichment: fetch official site HTML and detect FR distributor for each actor."""
    import asyncio
    import httpx as _httpx
    from src.fetcher import fetch_and_clean

    async with _httpx.AsyncClient(
        headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'},
        follow_redirects=True,
        timeout=30.0,
    ) as client:
        for actor in actors:
            try:
                if actor.official_site:
                    text, status = await fetch_and_clean(actor.official_site, client=client)
                    if text:
                        actor = enrich_actor_from_html(actor, text, actor.official_site)
                # FR distributor detection (LLM call)
                try:
                    from src.llm import _check_budget
                    _check_budget()
                    verdict = await detect_fr_distributor(actor.canonical_name)
                    actor.fr_distributor_status = verdict.status
                    actor.fr_distributor_name = verdict.distributor_name
                except Exception as e:
                    log.warning(fr_distributor_skip, actor=actor.canonical_name, error=str(e))
            except Exception as e:
                log.error(enrich_actor_error, actor=actor.canonical_name, error=str(e))
    return actors
