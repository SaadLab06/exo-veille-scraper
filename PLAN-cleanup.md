# Plan — Cleaning the exoskeleton actors list + adding products per brand

**Date:** 2026-05-31
**Trigger:** Boss feedback —
1. HMT (France) is on exoskeletonreport.com but missing from our Airtable.
2. The list isn't clean — e.g. **Thales is neither an exoskeleton manufacturer nor a reseller** and must be removed.
3. He needs **the list of exoskeletons (products) per brand** — having the actual products proves each brand is a reliable exoskeleton actor.

## Diagnosis (root cause)

The list started at **106 actors** (103 synced to Airtable). Three defects:

1. **Non-exoskeleton companies** polluted the list — a defense-contractor / generic discovery sweep added firms that make no exoskeleton. They all share the tell: empty `segments` + `confidence 0.1`.
   - Defense primes: **Thales** (boss-flagged), Elbit, Northrop Grumman, Rheinmetall, QinetiQ, BAE Systems, Saab, Aselsan, General Dynamics.
   - Other non-exo: General Electric, Bionic Power (PowerWalk = energy harvester), Bioness (FES, not exo), RoboGolfPro (golf-swing robot).
2. **Duplicates** — the same company entered 2–3× under legal vs. short names (Ekso Bionics ×2, Sarcos ×3, ReWalk/Lifeward ×3, Hyundai ×3, Panasonic/ActiveLink ×3, Samsung ×2, Ottobock ×2, German Bionic ×2, Bioservo/Ironhand, Parker/Indego, Fourier ×2, Hypershell ×2, Gogoa ×2, Laevo ×2, Lockheed ×2, NX Robotic ×2, Vigx/Kenqing, KineteK/Wearable Robotics, DIH/Hocoma).
3. **Missing brand** — HMT (France).
4. **No products** — no field captured each brand's exoskeleton models, so reliability couldn't be checked.

## Decisions

### A. Remove (13) — not exoskeleton manufacturers or resellers
Thales Group, Elbit Systems, Northrop Grumman, Rheinmetall AG, QinetiQ, BAE Systems, Saab AB, Aselsan, General Dynamics, General Electric, Bionic Power, Bioness (Bioventus), RoboGolfPro.

### B. Merge duplicates (26 aliases → canonical)
Keep the most recognized brand name; fold legal/long names in as aliases and union their data.

### C. Add HMT (France)
Manufacturer of passive occupational exoskeletons (Tarbes). Products: Plum', Moon, Wave, Light. Also integrates third-party support products (Japet.W+, SoftSkin) → partly distributor. Site: hmt-france.com.

### D. Products per brand (the reliability proof)
- Add a **`Produits`** summary field on the Acteurs table (model names at a glance).
- Populate the dedicated **Produits** Airtable table relationally: one record per exoskeleton model, linked to its brand (`Marque`).
- **Rule applied:** a brand is kept only if it has ≥1 real exoskeleton product. This is what removed the non-exo firms above.

### Data-quality fixes found during product research
- SEEPPO is **Chinese** (Guangzhou Shipeng), not Slovak.
- NX Robotic Rehabilitation is **Chinese** (Guangzhou Yikang), not Indian.
- Vigx is a consumer **brand of Kenqing** → merged.
- KineteK is a **division of Wearable Robotics SRL** → merged.
- Festool's **ExoActive** is a genuine shoulder exoskeleton → kept.
- Crimson Dynamics is **Chinese** (Dalian), not US.
- IUVO is a Comau/Össur JV (not Ottobock) behind MATE.

## Result
**106 → 68 clean, deduplicated, product-verified brands**, HMT added, products populated in both the Acteurs summary field and the relational Produits table.

## Execution steps
1. Catalog script → `data/actors.cleaned.json` (merge, remove, add HMT, attach products).
2. Model: add `products` field + `Produits` in `to_airtable_dict`.
3. Acteurs sync: add `Produits` field, delete non-canonical records, upsert 68.
4. Produits table: add `Marque` link, populate one record per product.
5. Verify: re-pull Airtable; confirm HMT present, no junk, products populated.
