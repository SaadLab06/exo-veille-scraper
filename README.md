# Veille Exo

Exoskeleton market actor discovery and Airtable sync.

Discovers every actor (brand/manufacturer) in the global exoskeleton market through iterative LLM-driven graph crawling, enriches each with official website, social URLs, e-commerce platform, and French distributor status, then syncs to an Airtable base.

---

## Setup

### 1. Clone and install

```bash
git clone <repo>
cd actors
pip install -e ".[dev]"
# Optional: install Playwright for JS-heavy sites
pip install -e ".[browser]"
playwright install chromium
```

### 2. Configure environment

```bash
cp .env.example .env
# Fill in your API keys (see table below)
```

### 3. Verify

```bash
python -c "from src.llm import smoke_test; import asyncio; print(asyncio.run(smoke_test()))"
# Expected: model=deepseek-v4-pro response=OK
```

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | Yes | — | DeepSeek API key (sk-...) |
| `DEEPSEEK_MODEL` | No | `deepseek-v4-pro` | Primary LLM model |
| `DEEPSEEK_FALLBACK_MODEL` | No | `deepseek-chat` | Fallback if primary model 404s |
| `AIRTABLE_PAT` | Yes | — | Airtable personal access token (pat...) |
| `AIRTABLE_BASE_ID` | Yes | — | Airtable base ID (app...) |
| `AIRTABLE_TABLE_ACTEURS` | No | `Acteurs` | Table name for actors |
| `SERPAPI_KEY` | No | — | SerpAPI key for Google search (optional; falls back to raw HTML parsing) |
| `LOG_LEVEL` | No | `INFO` | Logging level (DEBUG, INFO, WARNING) |
| `MAX_ITERATIONS` | No | `8` | Max discovery loop iterations |
| `MAX_COST_USD` | No | `5.00` | Budget cap in USD (pipeline stops at 90% of this) |
| `SATURATION_THRESHOLD` | No | `0.05` | Discovery rate below which loop terminates (5% new actors per iteration) |

---

## Commands

### Discover actors (Stages 1-5)

```bash
python -m src.main discover
```

Fetches seed URLs, extracts actor mentions via DeepSeek, normalizes/deduplicates, and runs the saturation loop. Writes confirmed actors to `data/actors.json` and unconfirmed (single-source) to `data/unconfirmed.json`.

**Dev mode (no real LLM or HTTP):**

```bash
python -m src.main discover --fake-saturate
```

### Enrich actors (Stage 6)

```bash
python -m src.main enrich
```

For each confirmed actor: detects e-commerce platform (deterministic HTML fingerprinting), parses social URLs (LinkedIn/Instagram/YouTube/X), and queries French distributor status (DeepSeek thinking mode).

### Sync to Airtable (Stage 7)

```bash
# Dry run — see what would be written without touching Airtable
python -m src.main sync --dry-run

# Real sync
python -m src.main sync
```

### Full pipeline

```bash
# Dry run — no Airtable write
python -m src.main run-all --dry-run

# Dev mode — no real LLM, no HTTP
python -m src.main run-all --fake-saturate --dry-run

# Production run
python -m src.main run-all
```

---

## Output Files

| File | Description |
|---|---|
| `data/seeds.json` | Seed source URLs (6) and known actors (30) from Lukas's brief |
| `data/actors.json` | Master confirmed actors list (persists between runs, upserted idempotently) |
| `data/unconfirmed.json` | Single-source mentions awaiting corroboration |
| `data/runs/latest.json` | RunSnapshot from the most recent run |
| `data/runs/<timestamp>_run.json` | Archived snapshot per run |

---

## Architecture

```
STAGE 1: SEEDS
  Load seed source URLs + 30 known actors -> frontier_queue

STAGE 2: FETCH + EXTRACT (parallel)
  For each URL:
    - Fetch HTML (httpx, fallback Playwright for JS-heavy sites)
    - Strip to readable text (selectolax)
    - DeepSeek V4 Pro extracts brand mentions -> ActorMention[]

STAGE 3: NORMALIZE + DEDUP
    - Fuzzy match against existing actors (rapidfuzz, threshold 88)
    - LLM disambiguation pass for borderline cases (78-87 score)
    - Update master actors list

STAGE 4: PER-ACTOR EXPANSION (iterative)
  For each new actor:
    - Crawl official site expansion pages (/about, /blog, /products, ...)
    - Re-run Stage 2 extraction on these pages

STAGE 5: SATURATION CHECK
  discovery_rate = new_actors_this_iter / total_known
  Stop if rate < 5% for 2 consecutive iterations, or after 8 iterations max

STAGE 6: ENRICHMENT
  For each confirmed actor:
    - E-commerce platform (Shopify/WooCommerce/custom/none) via HTML fingerprinting
    - FR distributor status (LLM thinking mode with web search)
    - Social URLs (LinkedIn/Instagram/YouTube/X from site footer/header)

STAGE 7: AIRTABLE SYNC
    - Map enriched actors -> Airtable Acteurs schema
    - batch_upsert with key_fields=["Nom"]
    - Attempt to create "Opportunites FR" filtered view (falls back to manual step)
```

### Key design decisions

- **Two-source confirmation**: an actor is only written to `actors.json` and synced to Airtable when it has been mentioned by at least 2 independent source URLs. Single-source mentions go to `unconfirmed.json` for review.
- **Budget enforcement**: all LLM calls go through `_check_budget()`. Pipeline exits discovery loop at 90% of `MAX_COST_USD` (`$4.50` by default) and raises `BudgetExceededError` if the cap is exceeded.
- **Saturation loop**: terminates when the discovery rate drops below 5% for 2 consecutive iterations — not when a fixed count is reached.
- **Idempotency**: `data/actors.json` persists between runs. Re-running the same pipeline with the same data produces the same Airtable state (upsert with `key_fields=["Nom"]`).

---

## Airtable Field Mapping

| Python field | Airtable field | Type |
|---|---|---|
| `canonical_name` | Nom | text |
| `segments` | Segment | multi-select |
| `country` | Pays | text |
| `official_site` | Site officiel | url |
| `products_page` | Page produits/catalogue | url |
| `social.linkedin` | LinkedIn | url |
| `social.instagram` | Instagram | url |
| `social.youtube` | YouTube | url |
| `social.twitter` | X | url |
| `ecommerce_platform` | Plateforme e-commerce | text |
| `fr_distributor_status` | Distributeur FR | select (Oui/Non/A verifier) |
| `fr_distributor_name` | Qui | text |
| `notes` | Notes | long text |

---

## Tests

```bash
python -m pytest tests/ -v
# 63 tests, 0 failures
```

---

## Production Run — Cost & Runtime Estimate

- **Cost**: $3-5 USD at current DeepSeek V4 Pro pricing ($0.27/1M input, $1.10/1M output)
- **Runtime**: 30-90 minutes on typical broadband
- **Budget cap**: hardcoded at $5.00 (configurable via `MAX_COST_USD`)

See `RUN_PRODUCTION.md` for the full production runbook.
