# -*- coding: utf-8 -*-
"""Delete Acteurs records that are not in the cleaned canonical set
(13 non-exoskeleton firms + 24 duplicate aliases). User-approved.

Run: python scripts/delete_noncanonical.py
"""
from __future__ import annotations

import json
import os
from dotenv import load_dotenv
from pyairtable import Api

load_dotenv()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEANED = os.path.join(ROOT, "data", "actors.cleaned.json")
PAT = os.environ["AIRTABLE_PAT"]
BASE = os.environ["AIRTABLE_BASE_ID"]
TABLE = os.environ.get("AIRTABLE_TABLE_ACTEURS", "Acteurs")


def main() -> None:
    canonical = {a["canonical_name"] for a in json.load(open(CLEANED, encoding="utf-8"))}
    api = Api(PAT)
    table = api.table(BASE, TABLE)
    live = table.all(fields=["Nom"])
    to_delete = [(r["id"], r["fields"].get("Nom")) for r in live if r["fields"].get("Nom") not in canonical]
    print("deleting", len(to_delete), "records:")
    for _, n in sorted(to_delete, key=lambda x: (x[1] or "").lower()):
        print("  -", n)
    ids = [i for i, _ in to_delete]
    for i in range(0, len(ids), 10):
        table.batch_delete(ids[i:i + 10])
    print("deleted", len(ids))


if __name__ == "__main__":
    main()
