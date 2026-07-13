# -*- coding: utf-8 -*-
"""Populate the relational Produits table: one record per exoskeleton product,
linked to its brand in Acteurs via a 'Marque' link field. Additive only.

Run: python scripts/populate_produits.py
"""
from __future__ import annotations

import json
import os
import httpx
from dotenv import load_dotenv
from pyairtable import Api

load_dotenv()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEANED = os.path.join(ROOT, "data", "actors.cleaned.json")
PAT = os.environ["AIRTABLE_PAT"]
BASE = os.environ["AIRTABLE_BASE_ID"]
ACTEURS_ID = "tblARNIgjgPxAUvzP"
HEADERS = {"Authorization": f"Bearer {PAT}", "Content-Type": "application/json"}


def ensure_link_fields(produits_id: str, existing: set[str]) -> None:
    fields = [
        {"name": "Marque", "type": "multipleRecordLinks", "options": {"linkedTableId": ACTEURS_ID}},
        {"name": "Segment", "type": "multipleSelects", "options": {"choices": [
            {"name": "Grand public"}, {"name": "Passif lombaire"},
            {"name": "Industriel B2B"}, {"name": "Médical"}]}},
    ]
    for f in fields:
        if f["name"] in existing:
            print(f"field {f['name']} exists")
            continue
        r = httpx.post(f"https://api.airtable.com/v0/meta/bases/{BASE}/tables/{produits_id}/fields",
                       headers=HEADERS, json=f, timeout=20)
        print(f"create field {f['name']}:", r.status_code, r.text[:160])


def main() -> None:
    cleaned = json.load(open(CLEANED, encoding="utf-8"))
    api = Api(PAT)

    # table ids + existing fields
    meta = httpx.get(f"https://api.airtable.com/v0/meta/bases/{BASE}/tables", headers=HEADERS, timeout=20).json()
    produits_id = next(t["id"] for t in meta["tables"] if t["name"] == "Produits")
    produits_fields = {f["name"] for t in meta["tables"] if t["name"] == "Produits" for f in t["fields"]}

    ensure_link_fields(produits_id, produits_fields)

    acteurs = api.table(BASE, ACTEURS_ID)
    name_to_id = {r["fields"].get("Nom"): r["id"] for r in acteurs.all(fields=["Nom"])}

    produits = api.table(BASE, produits_id)
    existing_products = {(r["fields"].get("Name"),
                          tuple(r["fields"].get("Marque", []))) for r in produits.all()}

    new_records = []
    skipped = 0
    for a in cleaned:
        brand = a["canonical_name"]
        bid = name_to_id.get(brand)
        if not bid:
            print("WARN no brand id for", brand)
            continue
        for prod in a.get("products", []):
            key = (prod, (bid,))
            if key in existing_products:
                skipped += 1
                continue
            new_records.append({"Name": prod, "Marque": [bid], "Segment": a.get("segments") or []})

    print(f"creating {len(new_records)} product records, skipping {skipped} already present")
    for i in range(0, len(new_records), 10):
        produits.batch_create(new_records[i:i + 10], typecast=True)
    print("done")


if __name__ == "__main__":
    main()
