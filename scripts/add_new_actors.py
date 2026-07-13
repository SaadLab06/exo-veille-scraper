# -*- coding: utf-8 -*-
"""Add newly-discovered actors (manufacturers + FR distributors) to Airtable.

- Adds a 'Type' field (Fabricant / Distributeur / Fabricant+Distributeur).
- Ingests new manufacturers with Page produits/catalogue + products + product links.
- Ingests FR distributors (Type=Distributeur), listing the brands they distribute.
- Dedups across source files and against the existing actors.
- Creates linked Produits records (with 'Lien produit').
- Appends new actors to data/actors.json.

Additive only — no deletions. Run: python scripts/add_new_actors.py
"""
from __future__ import annotations

import json
import os
import re
import httpx
from dotenv import load_dotenv
from pyairtable import Api

load_dotenv()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = os.environ["AIRTABLE_PAT"]
BASE = os.environ["AIRTABLE_BASE_ID"]
ACTEURS_ID = "tblARNIgjgPxAUvzP"
H = {"Authorization": f"Bearer {PAT}", "Content-Type": "application/json"}

SKIP = {"kinetek", "bionicpower", "hmt"}  # already merged/removed/exists


def norm(n: str) -> str:
    n = re.sub(r"\(.*?\)", "", n or "").lower()
    n = re.sub(r"\b(inc|ltd|llc|gmbh|srl|co|corp|corporation|technologies|technologie|robotics|sas|pte|ag|se|kgaa|company|group)\b", "", n)
    return re.sub(r"[^a-z0-9]", "", n)


def main() -> None:
    actors = json.load(open(os.path.join(ROOT, "data", "actors.json"), encoding="utf-8"))
    existing = set()
    for a in actors:
        existing.add(norm(a["canonical_name"]))
        for al in a.get("aliases", []):
            existing.add(norm(al))

    mfrs = json.load(open(os.path.join(ROOT, "data", "_new_agent1.json"), encoding="utf-8"))
    mfrs += json.load(open(os.path.join(ROOT, "data", "_new_french.json"), encoding="utf-8"))
    dists = json.load(open(os.path.join(ROOT, "data", "_new_distributors.json"), encoding="utf-8"))

    # Dedup manufacturers across files and vs existing
    seen, clean_mfrs = set(), []
    for m in mfrs:
        key = norm(m["name"])
        if key in SKIP or key in existing or key in seen:
            continue
        if not m.get("is_exoskeleton_actor") or not [p for p in m.get("products", []) if p.get("name")]:
            continue
        seen.add(key)
        clean_mfrs.append(m)

    api = Api(PAT)
    acteurs = api.table(BASE, ACTEURS_ID)

    # Ensure 'Type' field
    meta = httpx.get(f"https://api.airtable.com/v0/meta/bases/{BASE}/tables", headers=H, timeout=20).json()
    at = next(t for t in meta["tables"] if t["id"] == ACTEURS_ID)
    produits_id = next(t["id"] for t in meta["tables"] if t["name"] == "Produits")
    if "Type" not in {f["name"] for f in at["fields"]}:
        r = httpx.post(f"https://api.airtable.com/v0/meta/bases/{BASE}/tables/{ACTEURS_ID}/fields", headers=H,
                       json={"name": "Type", "type": "singleSelect", "options": {"choices": [
                           {"name": "Fabricant"}, {"name": "Distributeur"}, {"name": "Fabricant+Distributeur"}]}}, timeout=20)
        print("add Type field:", r.status_code, r.text[:120])

    # Build Acteurs upsert records
    new_actor_records, new_actor_json = [], []
    for m in clean_mfrs:
        prod_names = [p["name"] for p in m.get("products", []) if p.get("name")]
        fr = "Fabricant+Distributeur" if m["name"].startswith("Ergosanté") else "Fabricant"
        rec = {
            "Nom": m["name"], "Pays": m.get("country"), "Segment": m.get("segments") or [],
            "Site officiel": m.get("official_site"), "Page produits/catalogue": m.get("products_page"),
            "Distributeur FR": m.get("fr_distributor_status", "À vérifier"),
            "Qui": m.get("fr_distributor_name"), "Type": fr,
            "Produits": "\n".join(prod_names),
            "Notes": "Ajouté via agrégateurs (exoskeletonreport / exoskeletonstore / portails FR).",
        }
        new_actor_records.append({"fields": {k: v for k, v in rec.items() if v not in (None, [], "")}})
        new_actor_json.append({
            "canonical_name": m["name"], "aliases": [], "country": m.get("country"),
            "segments": m.get("segments") or [], "official_site": m.get("official_site"),
            "products_page": m.get("products_page"),
            "social": {"linkedin": None, "instagram": None, "youtube": None, "twitter": None},
            "ecommerce_platform": None, "fr_distributor_status": m.get("fr_distributor_status", "À vérifier"),
            "fr_distributor_name": m.get("fr_distributor_name"), "sources": [],
            "products": prod_names, "confidence_score": 0.5,
            "notes": rec["Notes"], "type": fr,
        })

    for d in dists:
        if norm(d["name"]) in existing:
            continue
        rec = {
            "Nom": d["name"], "Pays": d.get("country"), "Segment": d.get("segments") or [],
            "Site officiel": d.get("official_site"), "Page produits/catalogue": d.get("products_page"),
            "Distributeur FR": "Oui", "Type": "Distributeur",
            "Produits": "Distribue: " + ", ".join(d.get("distributes", [])),
            "Notes": "Distributeur/revendeur FR. Marques: " + ", ".join(d.get("distributes", [])),
        }
        new_actor_records.append({"fields": {k: v for k, v in rec.items() if v not in (None, [], "")}})
        new_actor_json.append({
            "canonical_name": d["name"], "aliases": [], "country": d.get("country"),
            "segments": d.get("segments") or [], "official_site": d.get("official_site"),
            "products_page": d.get("products_page"),
            "social": {"linkedin": None, "instagram": None, "youtube": None, "twitter": None},
            "ecommerce_platform": None, "fr_distributor_status": "Oui",
            "fr_distributor_name": None, "sources": [], "products": [],
            "confidence_score": 0.5, "notes": rec["Notes"], "type": "Distributeur",
        })

    print(f"new manufacturers: {len(clean_mfrs)} | distributors: {len([r for r in new_actor_records])-len(clean_mfrs)}")
    print(f"upserting {len(new_actor_records)} new Acteurs records...")
    acteurs.batch_upsert(new_actor_records, key_fields=["Nom"], typecast=True)

    # Backfill Type=Fabricant on existing rows lacking it
    all_rows = acteurs.all(fields=["Nom", "Type"])
    dist_names = {d["name"] for d in dists}
    backfill = []
    for r in all_rows:
        if not r["fields"].get("Type"):
            t = "Distributeur" if r["fields"].get("Nom") in dist_names else "Fabricant"
            backfill.append({"id": r["id"], "fields": {"Type": t}})
    if backfill:
        acteurs.batch_update(backfill, typecast=True)
        print("backfilled Type on", len(backfill), "existing rows")

    # Create Produits records for new manufacturers (with Lien produit)
    name_to_id = {r["fields"].get("Nom"): r["id"] for r in acteurs.all(fields=["Nom"])}
    produits = api.table(BASE, produits_id)
    existing_prod = {(r["fields"].get("Name"), tuple(r["fields"].get("Marque", []))) for r in produits.all(fields=["Name", "Marque"])}
    prod_records = []
    for m in clean_mfrs:
        bid = name_to_id.get(m["name"])
        if not bid:
            continue
        for p in m.get("products", []):
            if not p.get("name"):
                continue
            if (p["name"], (bid,)) in existing_prod:
                continue
            f = {"Name": p["name"], "Marque": [bid], "Segment": m.get("segments") or []}
            if p.get("url"):
                f["Lien produit"] = p["url"]
            prod_records.append(f)
    print(f"creating {len(prod_records)} Produits records...")
    for i in range(0, len(prod_records), 10):
        produits.batch_create(prod_records[i:i + 10], typecast=True)

    # Append to local actors.json
    actors += new_actor_json
    json.dump(actors, open(os.path.join(ROOT, "data", "actors.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("local actors.json now has", len(actors), "actors")


if __name__ == "__main__":
    main()
