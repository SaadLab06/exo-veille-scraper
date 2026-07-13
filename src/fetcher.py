"""HTTP fetcher with robots.txt compliance, retry, per-domain concurrency, and Playwright fallback."""
from __future__ import annotations

import asyncio
import urllib.robotparser
from collections import defaultdict
from urllib.parse import urlparse

import httpx
import structlog
from selectolax.parser import HTMLParser

log = structlog.get_logger(__name__)

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
TIMEOUT = 30.0
MAX_RETRIES = 3
MAX_TEXT_CHARS = 50_000

# Per-domain semaphores (max 2 concurrent per domain)
_domain_semaphores: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(2))

# Robots cache
_robots_cache: dict[str, urllib.robotparser.RobotFileParser] = {}

# Playwright availability flag — set at import time
try:
    from playwright.async_api import async_playwright
    _PLAYWRIGHT_AVAILABLE = True
except ImportError:
    _PLAYWRIGHT_AVAILABLE = False
    async_playwright = None  # type: ignore


def _get_domain(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


async def _fetch_robots(domain: str, client: httpx.AsyncClient) -> urllib.robotparser.RobotFileParser:
    if domain in _robots_cache:
        return _robots_cache[domain]
    rp = urllib.robotparser.RobotFileParser()
    robots_url = f"{domain}/robots.txt"
    try:
        resp = await client.get(robots_url, timeout=10.0)
        rp.parse(resp.text.splitlines())
    except Exception:
        rp.allow_all = True
    _robots_cache[domain] = rp
    return rp


def _is_allowed(rp: urllib.robotparser.RobotFileParser, url: str) -> bool:
    try:
        return rp.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def _strip_html(html: str) -> str:
    """Strip HTML to readable text using selectolax."""
    try:
        tree = HTMLParser(html)
        for tag in tree.css("script, style, nav, footer, header, aside, noscript, iframe"):
            tag.decompose()
        text = tree.body.text(separator="\n") if tree.body else tree.text()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return "\n".join(lines)[:MAX_TEXT_CHARS]
    except Exception as e:
        log.warning("html_strip_error", error=str(e))
        return html[:MAX_TEXT_CHARS]


def _is_empty_or_noscript(html: str) -> bool:
    """Return True if the page looks JS-only (empty body or noscript warning)."""
    lower = html.lower()
    if "<noscript>" in lower and len(html) < 5000:
        return True
    try:
        tree = HTMLParser(html)
        body_text = tree.body.text().strip() if tree.body else ""
        return len(body_text) < 200
    except Exception:
        return False


async def fetch_with_playwright(url: str) -> tuple[str, int]:
    """Fetch a JS-rendered page using Playwright. Returns (stripped_text, status_code)."""
    if not _PLAYWRIGHT_AVAILABLE:
        raise RuntimeError("Playwright is not installed. Install with: pip install playwright && playwright install chromium")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            response = await page.goto(url, timeout=int(TIMEOUT * 1000))
            html = await page.content()
            status = response.status if response else 200
            text = _strip_html(html)
            log.debug("playwright_fetch_done", url=url, chars=len(text), status=status)
            return text, status
        finally:
            await browser.close()


async def fetch_and_clean(url: str, client: httpx.AsyncClient | None = None, force_playwright: bool = False) -> tuple[str, int]:
    """Fetch a URL and return (stripped_text, status_code).

    If force_playwright=True, skips httpx and goes straight to Playwright.
    If page is detected as JS-only and Playwright is available, auto-fallback.
    """
    if force_playwright:
        return await fetch_with_playwright(url)

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            timeout=TIMEOUT,
        )

    domain = _get_domain(url)
    sem = _domain_semaphores[domain]

    try:
        async with sem:
            rp = await _fetch_robots(domain, client)
            if not _is_allowed(rp, url):
                log.info("robots_disallowed", url=url)
                return "", 0

            last_error = None
            for attempt in range(MAX_RETRIES):
                try:
                    resp = await client.get(url, timeout=TIMEOUT)
                    resp.raise_for_status()
                    html = resp.text
                    status = resp.status_code

                    if _is_empty_or_noscript(html):
                        if _PLAYWRIGHT_AVAILABLE:
                            log.info("page_needs_playwright_auto_fallback", url=url)
                            return await fetch_with_playwright(url)
                        else:
                            log.info("page_needs_playwright_unavailable", url=url)
                            return "", status

                    text = _strip_html(html)
                    log.debug("fetched_page", url=url, chars=len(text), status=status)
                    return text, status

                except httpx.HTTPStatusError as e:
                    if e.response.status_code in (429, 503):
                        wait = 2 ** attempt
                        log.warning("rate_limited", url=url, attempt=attempt, wait=wait)
                        await asyncio.sleep(wait)
                        last_error = e
                        continue
                    if e.response.status_code == 403 and _PLAYWRIGHT_AVAILABLE:
                        log.info("blocked_403_playwright_fallback", url=url)
                        return await fetch_with_playwright(url)
                    log.warning("http_error", url=url, status=e.response.status_code)
                    return "", e.response.status_code
                except Exception as e:
                    wait = 2 ** attempt
                    log.warning("fetch_error", url=url, attempt=attempt, error=str(e))
                    await asyncio.sleep(wait)
                    last_error = e

            log.error("fetch_failed_all_retries", url=url, error=str(last_error))
            return "", 0
    finally:
        if own_client:
            await client.aclose()


async def fetch_page(url: str, client: httpx.AsyncClient | None = None) -> tuple[str, bool]:
    """Legacy interface: fetch and return (stripped_text, needs_playwright).

    needs_playwright=True only when page is JS-only AND playwright is unavailable.
    """
    text, status = await fetch_and_clean(url, client=client)
    # If text is empty and page was not an error, it might need playwright
    needs_playwright = (text == "" and status == 0) or (text == "" and status == 200)
    return text, needs_playwright


async def fetch_pages_parallel(urls: list[str]) -> list[tuple[str, str, bool]]:
    """Fetch multiple URLs in parallel. Returns list of (url, text, needs_playwright)."""
    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=TIMEOUT,
    ) as client:
        tasks = [fetch_and_clean(url, client) for url in urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    output = []
    for url, result in zip(urls, results):
        if isinstance(result, Exception):
            log.error("fetch_page_exception", url=url, error=str(result))
            output.append((url, "", False))
        else:
            text, status = result
            needs_playwright = (text == "" and status in (0, 200))
            output.append((url, text, needs_playwright))
    return output
