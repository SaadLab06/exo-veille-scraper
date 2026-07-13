# Production Run Runbook

**Estimated cost:** $3-5 USD  
**Estimated runtime:** 30-90 minutes  
**Writes to:** `data/actors.json`, `data/unconfirmed.json`, `data/runs/`, Airtable `Acteurs` table

---

## Pre-flight Checklist

1. Confirm `.env` has valid `DEEPSEEK_API_KEY`, `AIRTABLE_PAT`, `AIRTABLE_BASE_ID`
2. Verify connectivity:
   ```bash
   python -c "from src.llm import smoke_test; import asyncio; print(asyncio.run(smoke_test()))"
   # Expected: model=deepseek-v4-pro response=OK
   ```
3. Dry-run sync to confirm Airtable field mapping is correct:
   ```bash
   python -m src.main sync --dry-run
   # Should print: would_upsert=30 with Nom, Segment, Pays, Distributeur FR fields
   ```
4. Optionally clean state for a fresh run:
   ```bash
   # Remove previous actors (optional — re-running is safe/idempotent)
   del data\actors.json
   del data\unconfirmed.json
   ```

---

## Execute Production Run

```bash
python -m src.main run-all 2>&1 | tee data/runs/run.log
```

---

## What to Watch For

| Log message | Meaning |
|---|---|
| `discovery_iteration_start iteration=N` | Loop iteration N starting |
| `new_actor_discovered name=X` | New actor found |
| `saturation_reached` | Discovery loop converged — stopping normally |
| `budget_threshold_breached cost_usd=X` | 90% of budget reached — stopping early |
| `airtable_sync_done upserted=N` | N records written to Airtable |
| `manual_step_required` | View creation failed — create manually in Airtable |
| `BudgetExceededError` | Budget cap hit — check cost and raise MAX_COST_USD if needed |

---

## Post-Run Acceptance Checks

Run these after `run-all` completes to verify all 12 ACs from PRD section 10:

```bash
# AC1: Acteurs table populated
python -m src.main sync --dry-run
# Expected: would_upsert > 0

# AC2: All 30 known actors present
python -c "
import json
actors = json.load(open('data/actors.json'))
names = {a['canonical_name'] for a in actors}
known = ['Ekso Bionics','ReWalk','SuitX','Ottobock','Cyberdyne','Sarcos','German Bionic',
         'Wandercraft','Comau','Skelex','Laevo','Noonee','Lockheed Martin','Parker Hannifin',
         'Hyundai','Samsung','Panasonic','Honda','Toyota','Fourier Intelligence','ULS Robotics',
         'ExoAtlet','Indego','Rex Bionics','Hocoma','Bionik Laboratories','Myomo','Bioservo',
         'Exhauss','Mawashi']
missing = [k for k in known if k not in names]
print('Total confirmed:', len(actors))
print('Missing from known 30:', missing or 'None')
"

# AC3: At least 50 total actors
python -c "
import json
actors = json.load(open('data/actors.json'))
print('Total actors:', len(actors), '(need >= 50)')
"

# AC9: Saturation within 8 iterations
python -c "
import json
d = json.load(open('data/runs/latest.json'))
print('Iterations:', d['iterations'], '(need <= 8)')
print('Saturation reached:', d.get('saturation_reached', 'see log'))
"

# AC10: Token cost < $5
python -c "
import json
d = json.load(open('data/runs/latest.json'))
print('Cost USD:', d['total_cost_usd'], '(need < 5.00)')
"

# AC11: actors.json persists (re-run is idempotent)
python -m src.main sync --dry-run
# Should still show same records — upsert is idempotent

# AC12: No crashed pipeline
python -c "
import json
d = json.load(open('data/runs/latest.json'))
print('Errors:', d['errors'] or 'None')
"
```

---

## AC7 — "Opportunites FR" View

If `check_view` logged `manual_step_required`, create the view manually in Airtable:

1. Open the `Acteurs` table in Airtable
2. Click **+ Add a view** -> **Grid view**
3. Name it `Opportunites FR`
4. Add filter: **Distributeur FR** is **Non**
5. Save

---

## Rollback

If Airtable sync produced bad data:

- The source of truth is `data/actors.json` and `data/runs/<timestamp>_run.json`
- To revert Airtable to a previous state: re-run `python -m src.main sync` after restoring `data/actors.json` from a backup
- Since sync uses `batch_upsert` with `key_fields=["Nom"]`, re-running is safe and idempotent
- If fields were incorrectly mapped, check `Actor.to_airtable_dict()` in `src/models.py` against PRD section 5.7
