# -*- coding: utf-8 -*-
"""NON-DESTRUCTIVE: add 'Produits' field + upsert the 68 cleaned actors.

Does NOT delete anything. Creates HMT, fills products, corrects fields on the
existing brands. Deletion of junk/duplicate records is handled separately with
explicit user sign-off (scripts/delete_noncanonical.py).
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
TABLE = os.environ.get("AIRTABLE_TABLE_ACTEURS", "Acteurs")
HEADERS = {"Authorization": f"Bearer {PAT}", "Content-Type": "application/json"}


def to_airtable_dict(a: dict) -> dict:
    soc = a.get("social") or {}
    rec = {
        "Nom": a["canonical_name"],
        "Segment": a.get("segments") or [],
        "Pays": a.get("country"),
        "Site officiel": a.get("official_site"),
        "Page produits/catalogue": a.get("products_page"),
        "LinkedIn": soc.get("linkedin"),
        "Instagram": soc.get("instagram"),
        "YouTube": soc.get("youtube"),
        "X": soc.get("twitter"),
        "Plateforme e-commerce": a.get("ecommerce_platform"),
        "Distributeur FR": a.get("fr_distributor_status"),
        "Qui": a.get("fr_distributor_name"),
        "Produits": "\n".join(a.get("products", [])) if a.get("products") else None,
        "Notes": a.get("notes") or None,
    }
    return {k: v for k, v in rec.items() if v is not None}


def ensure_produits_field() -> None:
    r = httpx.get(f"https://api.airtable.com/v0/meta/bases/{BASE}/tables", headers=HEADERS, timeout=20)
    r.raise_for_status()
    for t in r.json()["tables"]:
        if t["name"] == "Acteurs":
            if "Produits" in {f["name"] for f in t["fields"]}:
                print("Produits field already exists")
                return
            cr = httpx.post(
                f"https://api.airtable.com/v0/meta/bases/{BASE}/tables/{t['id']}/fields",
                headers=HEADERS, json={"name": "Produits", "type": "multilineText"}, timeout=20,
            )
            print("create Produits field:", cr.status_code, cr.text[:200])
            return


def main() -> None:
    cleaned = json.load(open(CLEANED, encoding="utf-8"))
    ensure_produits_field()
    api = Api(PAT)
    table = api.table(BASE, TABLE)
    records = [{"fields": to_airtable_dict(a)} for a in cleaned]
    result = table.batch_upsert(records, key_fields=["Nom"], typecast=True)
    print("upserted", len(result), "records (no deletions)")


if __name__ == "__main__":
    main()
