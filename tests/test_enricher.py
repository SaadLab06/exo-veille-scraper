"""Phase 8 + Phase 10 acceptance tests: enricher deterministic detection."""
from __future__ import annotations

import pytest
from src.enricher import detect_ecommerce_platform, parse_social_urls, enrich_actor_from_html
from src.models import Actor, SocialUrls


# ---------------------------------------------------------------------------
# Phase 8 — Ecommerce platform detection
# ---------------------------------------------------------------------------

_SHOPIFY_CDN_HTML = """
<html><head></head><body>
<script src="https://cdn.shopify.com/s/files/1/0001/theme.js"></script>
<p>Buy our exoskeleton suits online.</p>
</body></html>
"""

_SHOPIFY_CART_JS_HTML = """
<html><head></head><body>
<script>fetch('/cart.js').then(r=>r.json())</script>
<p>Add to cart functionality.</p>
</body></html>
"""

_SHOPIFY_META_HTML = """
<html><head>
<meta name="generator" content="Shopify" />
</head><body><p>Shop now</p></body></html>
"""

_WOOCOMMERCE_HTML = """
<html><head></head><body>
<link rel="stylesheet" href="/wp-content/plugins/woocommerce/assets/css/woocommerce.css"/>
<p>Industrial exoskeleton shop</p>
</body></html>
"""

_WOOCOMMERCE_META_HTML = """
<html><head>
<meta name="generator" content="WooCommerce 8.0" />
</head><body><p>Buy exos</p></body></html>
"""

_WORDPRESS_NO_WOOCOMMERCE_HTML = """
<html><head></head><body>
<link href="/wp-content/themes/twentytwenty/style.css"/>
<p>Exoskeleton manufacturer blog</p>
</body></html>
"""

_NO_PLATFORM_HTML = """
<html><head></head><body>
<h1>Ekso Bionics</h1>
<p>We make medical exoskeletons for rehabilitation. Our EksoGT is used in clinics worldwide.
Contact us for clinical trial information and pricing for rehabilitation centers.</p>
</body></html>
"""


def test_detect_shopify_via_cdn():
    assert detect_ecommerce_platform(_SHOPIFY_CDN_HTML) == "Shopify"


def test_detect_shopify_via_cart_js():
    assert detect_ecommerce_platform(_SHOPIFY_CART_JS_HTML) == "Shopify"


def test_detect_shopify_via_meta_generator():
    assert detect_ecommerce_platform(_SHOPIFY_META_HTML) == "Shopify"


def test_detect_woocommerce_via_plugin_path():
    assert detect_ecommerce_platform(_WOOCOMMERCE_HTML) == "WooCommerce"


def test_detect_woocommerce_via_meta_generator():
    assert detect_ecommerce_platform(_WOOCOMMERCE_META_HTML) == "WooCommerce"


def test_detect_site_custom_plain_wordpress():
    assert detect_ecommerce_platform(_WORDPRESS_NO_WOOCOMMERCE_HTML) == "site custom"


def test_detect_pas_de_boutique():
    assert detect_ecommerce_platform(_NO_PLATFORM_HTML) == "pas de boutique"


def test_detect_empty_html():
    assert detect_ecommerce_platform("") == "pas de boutique"


def test_shopify_takes_priority_over_woocommerce():
    """If somehow both signals appear, Shopify wins (checked first)."""
    combined = _SHOPIFY_CDN_HTML + _WOOCOMMERCE_HTML
    assert detect_ecommerce_platform(combined) == "Shopify"


# ---------------------------------------------------------------------------
# Phase 10 — Social URL parsing
# ---------------------------------------------------------------------------

_FULL_SOCIAL_FOOTER_HTML = """
<html><head><title>Sarcos</title></head>
<body>
<header><p>Sarcos Technology and Robotics</p></header>
<main><p>We build industrial exoskeletons for the oil and gas industry.</p></main>
<footer>
  <a href="https://www.linkedin.com/company/sarcos-technology">LinkedIn</a>
  <a href="https://www.instagram.com/sarcosrobotics/">Instagram</a>
  <a href="https://www.youtube.com/channel/UCxyz123">YouTube</a>
  <a href="https://twitter.com/sarcosrobotics">Twitter</a>
</footer>
</body></html>
"""

_PARTIAL_SOCIAL_HTML = """
<html><head></head>
<body>
<footer>
  <a href="https://www.linkedin.com/company/eksobionics">Follow us on LinkedIn</a>
  <p>Contact: info@eksobionics.com</p>
</footer>
</body></html>
"""

_X_COM_SOCIAL_HTML = """
<html><head></head>
<body>
<footer>
  <a href="https://x.com/wandercraft">X / Twitter</a>
  <a href="https://www.linkedin.com/company/wandercraft">LinkedIn</a>
</footer>
</body></html>
"""

_NO_SOCIAL_HTML = """
<html><head></head>
<body>
<footer><p>Copyright 2024 Ottobock SE &amp; Co. KGaA</p></footer>
</body></html>
"""

_HEADER_SOCIAL_HTML = """
<html><head></head>
<body>
<header>
  <nav>
    <a href="https://www.linkedin.com/company/germanbionics">LinkedIn</a>
    <a href="https://www.instagram.com/german.bionic/">Instagram</a>
  </nav>
</header>
<main><p>German Bionic builds smart exoskeletons for logistics workers.</p></main>
<footer><p>&copy; German Bionic</p></footer>
</body></html>
"""


def test_parse_all_four_social_platforms():
    result = parse_social_urls(_FULL_SOCIAL_FOOTER_HTML)
    assert isinstance(result, SocialUrls)
    assert "sarcos" in result.linkedin.lower()
    assert "sarcosrobotics" in result.instagram.lower()
    assert "youtube.com" in result.youtube.lower()
    assert "sarcosrobotics" in result.twitter.lower()


def test_parse_partial_social_only_linkedin():
    result = parse_social_urls(_PARTIAL_SOCIAL_HTML)
    assert result.linkedin is not None
    assert "eksobionics" in result.linkedin.lower()
    assert result.instagram is None
    assert result.youtube is None
    assert result.twitter is None


def test_parse_x_com_as_twitter():
    result = parse_social_urls(_X_COM_SOCIAL_HTML)
    assert result.twitter is not None
    assert "x.com" in result.twitter or "twitter.com" in result.twitter


def test_parse_no_social_returns_empty():
    result = parse_social_urls(_NO_SOCIAL_HTML)
    assert isinstance(result, SocialUrls)
    assert result.linkedin is None
    assert result.instagram is None
    assert result.youtube is None
    assert result.twitter is None


def test_parse_social_from_header():
    result = parse_social_urls(_HEADER_SOCIAL_HTML)
    assert result.linkedin is not None
    assert result.instagram is not None


def test_parse_social_empty_html():
    result = parse_social_urls("")
    assert isinstance(result, SocialUrls)
    assert result.linkedin is None


def test_social_urls_are_pydantic_instance():
    result = parse_social_urls(_FULL_SOCIAL_FOOTER_HTML)
    assert isinstance(result, SocialUrls)
    # Verify it serializes cleanly
    d = result.model_dump()
    assert "linkedin" in d
    assert "instagram" in d
    assert "youtube" in d
    assert "twitter" in d


# ---------------------------------------------------------------------------
# Integration: enrich_actor_from_html
# ---------------------------------------------------------------------------

def test_enrich_actor_sets_ecommerce_and_social():
    html = """
    <html><head></head>
    <body>
    <script src="https://cdn.shopify.com/s/files/1/theme.js"></script>
    <footer>
      <a href="https://www.linkedin.com/company/testactor">LinkedIn</a>
    </footer>
    </body></html>
    """
    actor = Actor(canonical_name="TestActor")
    enrich_actor_from_html(actor, html)
    assert actor.ecommerce_platform == "Shopify"
    assert actor.social.linkedin is not None


def test_enrich_actor_no_store_no_social():
    actor = Actor(canonical_name="NoStore")
    enrich_actor_from_html(actor, _NO_PLATFORM_HTML)
    assert actor.ecommerce_platform == "pas de boutique"
    assert actor.social.linkedin is None
