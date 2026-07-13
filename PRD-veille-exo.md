# PRD — Veille Exo: Exoskeleton Market Actor Discovery & Airtable Sync

**Owner:** Saad
**Implementer:** Claude Code
**Status:** Ready for implementation
**Target completion:** Single end-to-end run delivering a populated "Acteurs" table in Airtable

---

## 1. Objective

Build a Python CLI application that:

1. **Discovers** every actor (brand/manufacturer) operating in the global exoskeleton market through iterative LLM-driven graph crawling of authoritative sources.
2. **Enriches** each discovered actor with: official website, products page, social URLs, e-commerce platform, French distributor status.
3. **Syncs** the structured result to an Airtable base named `Veille Exo`, table `Acteurs`.

The pipeline must reach **saturation** (no new actors found per iteration) before terminating. The goal is **market completeness**, not just covering the 30 actors already known.

---

## 2. Out of Scope

- The `Produits` and `Signaux` Airtable tables (schema only — no data written this run).
- n8n workflow integration / Phase 2 monitoring (separate project).
- Web UI / dashboard — this is a CLI tool.
- Multi-language translation of source pages (use LLM-native multilingual reading).

---

## 3. Tech Stack

| Component | Choice | Reason |
|---|---|---|
| Language | Python 3.11+ | Saad's primary AI/automation stack |
| LLM | DeepSeek V4 Pro (`deepseek-v4-pro`) | User-specified; 1M context, cheap, OpenAI-compatible |
| LLM SDK | `openai` (pointed at DeepSeek base URL) | Native OpenAI-compat |
| HTTP fetching | `httpx` (async) | Modern, async-capable |
| JS-rendered pages | `playwright` (fallback only) | Some brand sites are JS-heavy SPAs |
| HTML parsing | `selectolax` or `beautifulsoup4` | Fast HTML cleanup before LLM extraction |
| Airtable | `pyairtable` (latest) | Official-quality Python wrapper |
| Data validation | `pydantic` v2 | Strict schemas for actors/products |
| Config | `pydantic-settings` + `.env` | Standard |
| Logging | `structlog` | Structured logs for debugging discovery iterations |
| CLI | `typer` | Sub-commands for `discover`, `enrich`, `sync`, `run-all` |
| Concurrency | `asyncio` | Parallel page fetches |
| Tests | `pytest` | Unit tests for normalization + extraction parsing |

---

## 4. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     STAGE 1: SEEDS                          │
│  Load seed sources (aggregators, media, Wikipedia, known    │
│  actors from Lukas's brief) → frontier_queue                │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│            STAGE 2: FETCH + EXTRACT (parallel)              │
│  For each URL in queue:                                     │
│   - Fetch HTML (httpx, fallback playwright)                 │
│   - Strip to readable text                                  │
│   - DeepSeek V4 Pro extracts brand mentions → ActorMention[]│
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│           STAGE 3: NORMALIZE + DEDUP                        │
│   - Fuzzy match against existing actors (rapidfuzz)         │
│   - LLM disambiguation pass for borderline cases            │
│   - Update master actors.json                               │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│         STAGE 4: PER-ACTOR EXPANSION (iterative)            │
│  For each newly-confirmed actor:                            │
│   - Find official site (Google CSE or LLM-suggested)        │
│   - Crawl high-signal pages: /about, /blog, /news, /press,  │
│     /competitors, /comparison, /vs                          │
│   - Re-run Stage 2 extraction on these pages                │
│   - Push new actors back to queue                           │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│              STAGE 5: SATURATION CHECK                      │
│   discovery_rate = new_actors_this_iter / total_known       │
│   If discovery_rate < 0.05 for 2 consecutive iters → STOP   │
│   Else → loop back to Stage 4                               │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│                  STAGE 6: ENRICHMENT                        │
│  For each confirmed actor, fill required Airtable fields:   │
│   - Official site, products page                            │
│   - Social URLs (LinkedIn / IG / YT / X)                    │
│   - E-commerce platform (Shopify/Woo/custom/none)           │
│     via tech fingerprinting (cart.js, wp-content, generator)│
│   - FR distributor status (web search + LLM verdict)        │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│              STAGE 7: AIRTABLE SYNC                         │
│   - Map enriched actors → Airtable schema                   │
│   - batch_upsert with key_fields=["Nom"]                    │
│   - Log written/updated counts                              │
└─────────────────────────────────────────────────────────────┘
```

---

## 5. Detailed Stage Specifications

### 5.1 Stage 1 — Seeds (`src/seeds.py`)

Load from `data/seeds.json`. Two seed types:

**Source URLs** (to crawl for brand mentions):
```json
[
  "https://exoskeletonreport.com/product-category/exoskeleton-catalog/",
  "https://exoskeletonreport.com/",
  "https://en.wikipedia.org/wiki/Powered_exoskeleton",
  "https://exoskeletonstore.com/",
  "https://www.therobotreport.com/category/exoskeletons/",
  "https://wearablerobotics.com/members/"
]
```

**Known actors** (pre-seed the master DB so Stage 4 expansion starts wide):
Use the 30 actors from Lukas's brief, with their declared segments and countries.

### 5.2 Stage 2 — Fetch + Extract (`src/fetcher.py`, `src/extractor.py`)

**Fetcher:**
- Default: `httpx.AsyncClient` with `User-Agent: Mozilla/5.0 ... Veille-Exo/1.0`
- Retry 3x with exponential backoff
- Timeout 30s
- If response is mostly empty / contains `<noscript>` warnings → fallback to `playwright` for JS rendering
- Respect `robots.txt` (use `urllib.robotparser`)
- Rate limit: max 2 concurrent requests per domain

**Extractor:**
- Strip HTML to readable text using `selectolax` (drop nav/footer/script/style)
- Truncate to ~50K chars per page (DeepSeek handles 1M but keep prompts tight)
- DeepSeek V4 Pro call with `response_format={"type": "json_object"}`
- Use **non-thinking mode** for extraction (speed); **thinking mode** for dedup/disambiguation

**Extraction prompt (template):**
```
You are extracting exoskeleton brand/manufacturer mentions from a web page.

DEFINITIONS:
- Include: companies that design, manufacture, or sell exoskeletons (powered or passive).
- Exclude: research labs (unless commercializing), distributors/resellers (note them separately),
  general robotics companies without an exo product, journalists, analysts.

For each brand mentioned, return JSON:
{
  "actors": [
    {
      "name": "<canonical brand name as written>",
      "country_hint": "<country if inferable, else null>",
      "segment_hint": "<one of: Grand public | Passif lombaire | Industriel B2B | Médical | unknown>",
      "context_snippet": "<≤200 chars of surrounding text>",
      "confidence": "<high|medium|low>"
    }
  ],
  "distributors_mentioned": [
    {"distributor_name": "...", "for_brands": ["..."]}
  ]
}

Return ONLY valid JSON. No prose.

PAGE TEXT:
<<<{page_text}>>>
```

### 5.3 Stage 3 — Normalize + Dedup (`src/normalizer.py`)

- Lowercase + strip + remove suffixes (`SE`, `Inc`, `Ltd`, `GmbH`, `S.A.`, `Co.`) for matching key
- `rapidfuzz.fuzz.token_sort_ratio` ≥ 88 → treated as same actor
- Borderline (78–87) → LLM disambiguation call: "Are X and Y the same company?"
- Master record keeps:
  - `canonical_name` (longest non-suffixed form)
  - `aliases: [str]`
  - `sources: [{url, snippet, extracted_at}]`
  - `confidence_score`: derived from count of independent sources

### 5.4 Stage 4 — Per-Actor Expansion (`src/discovery.py`)

For each actor without a known `official_site`:

1. **Find official site**: DeepSeek prompt with web-known patterns + brand name. If uncertain, do a `httpx.get("https://www.google.com/search?q=...")` and parse top result. (Alternative: SerpAPI if Saad has a key — flag as optional env var `SERPAPI_KEY`.)
2. **Crawl expansion pages**: try these paths in order, stop after first 3 successes:
   ```
   /, /about, /about-us, /company,
   /blog, /news, /press, /media,
   /products, /catalog, /shop,
   /comparison, /vs, /competitors
   ```
3. Re-run Stage 2 extraction on retrieved pages.
4. **Limit per actor**: max 6 pages, max 30K total text fed to LLM.

### 5.5 Stage 5 — Saturation Detection (`src/discovery.py`)

After each full pass through the queue:
```python
discovery_rate = new_actors_this_iteration / total_known_actors
if discovery_rate < 0.05 and previous_rate < 0.05:
    stop = True
```
Also stop hard at `MAX_ITERATIONS=8` to prevent infinite loops on noisy sources.

### 5.6 Stage 6 — Enrichment (`src/enricher.py`)

For each confirmed actor:

**E-commerce platform detection** — check the official site root + products page:
- HTML contains `cdn.shopify.com` or `/cart.js` endpoint exists → **Shopify**
- HTML contains `wp-content/` or `wp-includes/` → **WooCommerce** (verify by checking `/?wc-ajax=...` or WooCommerce REST)
- `<meta name="generator">` reveals platform
- None of the above + has cart/checkout → **custom**
- No cart UI / contact-form only → **pas de boutique**

**FR distributor detection:**
- Query: `"{brand} distributeur France" OR "{brand} France revendeur"`
- Use SerpAPI if available, else parse Google HTML
- Pass top 5 results to DeepSeek (thinking mode):
  > Based on these results, does this brand have an official French distributor? If yes, name it. If unclear, say "À vérifier". Return JSON: `{"status": "Oui"|"Non"|"À vérifier", "distributor_name": "..." or null, "reasoning": "..."}`

**Social URLs**: parse footer/header of official site for `linkedin.com`, `instagram.com`, `youtube.com`, `twitter.com|x.com` links. Take first match per platform.

### 5.7 Stage 7 — Airtable Sync (`src/airtable_sync.py`)

```python
from pyairtable import Api

api = Api(settings.AIRTABLE_PAT)
table = api.table(settings.AIRTABLE_BASE_ID, settings.AIRTABLE_TABLE_ACTEURS)

records = [actor.to_airtable_dict() for actor in confirmed_actors]
result = table.batch_upsert(
    records,
    key_fields=["Nom"],
    typecast=True,
)
```

**Field mapping (`Actor → Airtable Acteurs`):**
| Pydantic field | Airtable field | Type |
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
| `fr_distributor_status` | Distributeur FR | select (Oui/Non/À vérifier) |
| `fr_distributor_name` | Qui | text |
| `notes` | Notes | long text |

---

## 6. Data Models (`src/models.py`)

```python
from pydantic import BaseModel, HttpUrl
from typing import Literal
from datetime import datetime

class SourceRef(BaseModel):
    url: HttpUrl
    snippet: str
    extracted_at: datetime

class SocialUrls(BaseModel):
    linkedin: HttpUrl | None = None
    instagram: HttpUrl | None = None
    youtube: HttpUrl | None = None
    twitter: HttpUrl | None = None

class Actor(BaseModel):
    canonical_name: str
    aliases: list[str] = []
    country: str | None = None
    segments: list[Literal["Grand public", "Passif lombaire", "Industriel B2B", "Médical"]] = []
    official_site: HttpUrl | None = None
    products_page: HttpUrl | None = None
    social: SocialUrls = SocialUrls()
    ecommerce_platform: Literal["Shopify", "WooCommerce", "site custom", "pas de boutique"] | None = None
    fr_distributor_status: Literal["Oui", "Non", "À vérifier"] = "À vérifier"
    fr_distributor_name: str | None = None
    sources: list[SourceRef] = []
    confidence_score: float = 0.0
    notes: str = ""

    def to_airtable_dict(self) -> dict:
        ...
```

---

## 7. DeepSeek V4 Pro Integration (`src/llm.py`)

```python
import os
from openai import AsyncOpenAI

client = AsyncOpenAI(
    api_key=os.environ["DEEPSEEK_API_KEY"],
    base_url="https://api.deepseek.com/v1",
)

async def extract_actors(page_text: str, source_url: str) -> dict:
    resp = await client.chat.completions.create(
        model="deepseek-v4-pro",
        messages=[
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": format_extraction_user_prompt(page_text, source_url)},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    return json.loads(resp.choices[0].message.content)
```

**Notes:**
- Use **non-thinking mode** (default) for high-volume extraction.
- Use **thinking mode** (`reasoning_effort="high"` if supported via OpenAI-compat, or fall back to native DeepSeek headers) for: dedup borderline cases, FR distributor verdict.
- Implement retry on rate-limit (429) with exponential backoff.
- Track token usage per stage, log totals at end.

---

## 8. Configuration (`.env.example`)

```
# LLM
DEEPSEEK_API_KEY=sk-...

# Airtable
AIRTABLE_PAT=pat...
AIRTABLE_BASE_ID=app...
AIRTABLE_TABLE_ACTEURS=Acteurs
AIRTABLE_TABLE_PRODUITS=Produits
AIRTABLE_TABLE_SIGNAUX=Signaux

# Optional
SERPAPI_KEY=
LOG_LEVEL=INFO
MAX_ITERATIONS=8
SATURATION_THRESHOLD=0.05
```

---

## 9. Project Structure

```
veille-exo/
├── .env.example
├── pyproject.toml
├── README.md
├── data/
│   ├── seeds.json              # source URLs + known actors
│   ├── actors.json             # master state (persisted between runs)
│   └── runs/
│       └── 2026-05-26_run.json # full snapshot per run
├── src/
│   ├── __init__.py
│   ├── config.py               # pydantic-settings
│   ├── models.py
│   ├── llm.py                  # DeepSeek client + extraction calls
│   ├── fetcher.py              # httpx + playwright fallback
│   ├── extractor.py            # HTML clean + LLM extraction
│   ├── normalizer.py           # dedup + alias merging
│   ├── discovery.py            # Stage 4 expansion + Stage 5 saturation
│   ├── enricher.py             # Stage 6 enrichment
│   ├── airtable_sync.py        # Stage 7 upsert
│   ├── prompts.py              # all LLM prompt templates
│   └── main.py                 # typer CLI entry point
└── tests/
    ├── test_normalizer.py
    └── test_extractor.py
```

**CLI:**
```bash
python -m src.main discover         # Stages 1-5
python -m src.main enrich           # Stage 6
python -m src.main sync             # Stage 7
python -m src.main run-all          # Full pipeline end-to-end
python -m src.main run-all --dry-run  # Skip Airtable write, dump JSON only
```

---

## 10. Acceptance Criteria

1. ✅ Running `python -m src.main run-all` produces a populated `Acteurs` table in the `Veille Exo` Airtable base.
2. ✅ All 30 actors from Lukas's brief are present and correctly segmented.
3. ✅ At minimum 50 actors total are discovered (sanity floor — global exo market has well over this).
4. ✅ For each actor: official site URL is populated when one exists publicly.
5. ✅ E-commerce platform field is populated for ≥80% of actors with a public website.
6. ✅ FR distributor status set to `Oui` / `Non` / `À vérifier` for every actor (no nulls).
7. ✅ A filtered Airtable view called `Opportunités FR` exists (auto-created via API or documented as manual step), filtered to `Distributeur FR = Non`.
8. ✅ Full run completes in < 90 minutes on a typical broadband connection.
9. ✅ Saturation detected within ≤8 iterations.
10. ✅ Token cost per full run < $5 USD at current DeepSeek V4 Pro pricing.
11. ✅ `data/actors.json` persists between runs so re-running is idempotent (uses upsert).
12. ✅ All HTTP errors and LLM parse errors are logged but do not crash the pipeline.

---

## 11. Edge Cases & Failure Modes

| Risk | Mitigation |
|---|---|
| LLM hallucinates a brand name | Require ≥2 independent sources before promoting to confirmed actor; log low-confidence single-source mentions to `data/unconfirmed.json` for review |
| Same brand under different names (e.g. "Ottobock" / "Otto Bock") | Fuzzy match + LLM disambiguation pass in Stage 3 |
| Foreign-language pages (Chinese, Japanese) | DeepSeek V4 Pro handles multilingual natively — pass raw text |
| Site blocks `httpx` user-agent | Set realistic UA, fall back to Playwright headless |
| Brand has multiple distributors in FR | Store first/primary in `Qui`, append others to `Notes` |
| Wikipedia returns disambiguation page | Treat as low-confidence, don't add to confirmed set without corroboration |
| Airtable rate limit (5 req/sec per base) | `pyairtable` handles this; use `batch_upsert` to stay well under |
| DeepSeek API outage | Retry with exponential backoff; if persistent, dump current state to `data/runs/` and exit with non-zero |
| Robots.txt forbids crawling | Respect it; log skipped URLs; don't fail pipeline |
| Actor mentioned has no website (defunct / academic) | Allow `official_site=None`, set notes to "no public web presence" |

---

## 12. Out-of-Scope / Future Phases

- **Phase 2 (n8n monitoring)**: separate workflow. The `Signaux` table schema must exist in Airtable but is not populated by this app.
- **Phase 3 (Produits table)**: deferred until actor list is validated by Lukas.
- **Web dashboard**: not needed; Airtable's native UI is sufficient.

---

## 13. Definition of Done

- [ ] Code in a GitHub repo (private)
- [ ] `README.md` with setup, env vars, and run instructions
- [ ] Successful end-to-end run logged with metrics (actors found per iteration, total tokens, runtime)
- [ ] Airtable `Acteurs` populated and filtered view created
- [ ] Saad reviews 10 random actors for accuracy → ≥9/10 correct = pass
- [ ] Handed to Lukas for validation before n8n Phase 2 kicks off
