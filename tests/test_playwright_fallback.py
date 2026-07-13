"""Phase 4 acceptance tests: Playwright fallback path in src/fetcher.py."""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_JS_ONLY_HTML = """<!DOCTYPE html>
<html><head><title>Test</title></head>
<body><noscript>You need JavaScript to run this app.</noscript></body>
</html>"""

_REAL_HTML = """<!DOCTYPE html>
<html><head><title>Ekso Bionics</title></head>
<body>
<h1>Ekso Bionics</h1>
<p>We build medical exoskeletons for rehabilitation. Our products help patients recover
from stroke, spinal cord injury, and other neurological conditions. Learn more about
our EksoGT and EksoNR devices used in clinics worldwide.</p>
</body>
</html>"""

_PLAYWRIGHT_RENDERED_TEXT = "Playwright rendered content about exoskeletons"


# ---------------------------------------------------------------------------
# Test: force_playwright=True path
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_force_playwright_path():
    """fetch_and_clean(url, force_playwright=True) must call fetch_with_playwright."""
    from src import fetcher

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", True), \
         patch.object(fetcher, "fetch_with_playwright", new=AsyncMock(return_value=(_PLAYWRIGHT_RENDERED_TEXT, 200))) as mock_pw:
        text, status = await fetcher.fetch_and_clean("https://example.com", force_playwright=True)

    mock_pw.assert_awaited_once_with("https://example.com")
    assert text == _PLAYWRIGHT_RENDERED_TEXT
    assert status == 200


@pytest.mark.asyncio
async def test_force_playwright_skips_httpx():
    """force_playwright=True must not make any httpx request."""
    from src import fetcher

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", True), \
         patch.object(fetcher, "fetch_with_playwright", new=AsyncMock(return_value=(_PLAYWRIGHT_RENDERED_TEXT, 200))), \
         patch("httpx.AsyncClient") as mock_client_cls:
        await fetcher.fetch_and_clean("https://example.com", force_playwright=True)

    mock_client_cls.assert_not_called()


# ---------------------------------------------------------------------------
# Test: auto-detection path
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_auto_detect_triggers_playwright_on_noscript():
    """fetch_and_clean auto-falls-back to Playwright when page is JS-only."""
    from src import fetcher

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = _JS_ONLY_HTML

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=mock_response)

    # Robots: allow all
    mock_rp = MagicMock()
    mock_rp.can_fetch = MagicMock(return_value=True)

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", True), \
         patch("httpx.AsyncClient", return_value=mock_client), \
         patch.object(fetcher, "_fetch_robots", new=AsyncMock(return_value=mock_rp)), \
         patch.object(fetcher, "fetch_with_playwright", new=AsyncMock(return_value=(_PLAYWRIGHT_RENDERED_TEXT, 200))) as mock_pw:
        text, status = await fetcher.fetch_and_clean("https://js-heavy-site.com")

    mock_pw.assert_awaited_once_with("https://js-heavy-site.com")
    assert text == _PLAYWRIGHT_RENDERED_TEXT
    assert status == 200


@pytest.mark.asyncio
async def test_auto_detect_no_playwright_needed_for_real_html():
    """fetch_and_clean must NOT call Playwright when httpx returns real content."""
    from src import fetcher

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = _REAL_HTML

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=mock_response)

    mock_rp = MagicMock()
    mock_rp.can_fetch = MagicMock(return_value=True)

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", True), \
         patch("httpx.AsyncClient", return_value=mock_client), \
         patch.object(fetcher, "_fetch_robots", new=AsyncMock(return_value=mock_rp)), \
         patch.object(fetcher, "fetch_with_playwright", new=AsyncMock()) as mock_pw:
        text, status = await fetcher.fetch_and_clean("https://eksobionics.com")

    mock_pw.assert_not_awaited()
    assert "Ekso Bionics" in text
    assert status == 200


# ---------------------------------------------------------------------------
# Test: fetch_with_playwright unit test (mocked playwright internals)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_with_playwright_returns_stripped_text():
    """fetch_with_playwright strips HTML and returns (text, status)."""
    from src import fetcher

    mock_page = AsyncMock()
    mock_page.content = AsyncMock(return_value=_REAL_HTML)

    mock_response = MagicMock()
    mock_response.status = 200

    mock_page.goto = AsyncMock(return_value=mock_response)
    mock_page.new_page = AsyncMock(return_value=mock_page)  # not used directly

    mock_browser = AsyncMock()
    mock_browser.new_page = AsyncMock(return_value=mock_page)
    mock_browser.close = AsyncMock()

    mock_chromium = AsyncMock()
    mock_chromium.launch = AsyncMock(return_value=mock_browser)

    mock_pw_ctx = AsyncMock()
    mock_pw_ctx.__aenter__ = AsyncMock(return_value=mock_pw_ctx)
    mock_pw_ctx.__aexit__ = AsyncMock(return_value=False)
    mock_pw_ctx.chromium = mock_chromium

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", True), \
         patch("src.fetcher.async_playwright", return_value=mock_pw_ctx):
        text, status = await fetcher.fetch_with_playwright("https://eksobionics.com")

    assert "Ekso Bionics" in text
    assert status == 200


@pytest.mark.asyncio
async def test_fetch_with_playwright_raises_when_unavailable():
    """fetch_with_playwright raises RuntimeError when playwright not installed."""
    from src import fetcher

    with patch.object(fetcher, "_PLAYWRIGHT_AVAILABLE", False):
        with pytest.raises(RuntimeError, match="Playwright is not installed"):
            await fetcher.fetch_with_playwright("https://example.com")


# ---------------------------------------------------------------------------
# Test: _is_empty_or_noscript detection
# ---------------------------------------------------------------------------

def test_is_empty_or_noscript_detects_noscript():
    from src.fetcher import _is_empty_or_noscript
    assert _is_empty_or_noscript(_JS_ONLY_HTML) is True


def test_is_empty_or_noscript_passes_real_html():
    from src.fetcher import _is_empty_or_noscript
    assert _is_empty_or_noscript(_REAL_HTML) is False


def test_is_empty_or_noscript_detects_empty_body():
    from src.fetcher import _is_empty_or_noscript
    empty = "<html><head><title>x</title></head><body>   </body></html>"
    assert _is_empty_or_noscript(empty) is True
