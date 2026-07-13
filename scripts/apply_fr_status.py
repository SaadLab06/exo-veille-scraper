# -*- coding: utf-8 -*-
"""Apply researched FR-distribution verdicts to the new manufacturers.
Updates Distributeur FR + Qui on Acteurs and local actors.json. Update-only.

Run: python scripts/apply_fr_status.py
"""
from __future__ import annotations

import json
import os
from dotenv import load_dotenv
from pyairtable import Api

load_dotenv()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = os.environ["AIRTABLE_PAT"]
BASE = os.environ["AIRTABLE_BASE_ID"]


def main() -> None:
    verdicts = {v["brand"]: v for v in json.load(open(os.path.join(ROOT, "data", "_fr_verdicts.json"), encoding="utf-8"))}
    api = Api(PAT)
    acteurs = api.table(BASE, "Acteurs")
    rows = acteurs.all(fields=["Nom", "Distributeur FR", "Qui"])

    updates = []
    counts = {"Oui": 0, "Non": 0, "À vérifier": 0}
    for r in rows:
        v = verdicts.get(r["fields"].get("Nom"))
        if not v:
            continue
        fields = {"Distributeur FR": v["fr_distributor_status"]}
        if v.get("fr_distributor_name"):
            fields["Qui"] = v["fr_distributor_name"]
        updates.append({"id": r["id"], "fields": fields})
        counts[v["fr_distributor_status"]] += 1
    for i in range(0, len(updates), 10):
        acteurs.batch_update(updates[i:i + 10], typecast=True)
    print("updated", len(updates), "actors |", counts)

    # local actors.json sync
    actors = json.load(open(os.path.join(ROOT, "data", "actors.json"), encoding="utf-8"))
    for a in actors:
        v = verdicts.get(a["canonical_name"])
        if v:
            a["fr_distributor_status"] = v["fr_distributor_status"]
            if v.get("fr_distributor_name"):
                a["fr_distributor_name"] = v["fr_distributor_name"]
    json.dump(actors, open(os.path.join(ROOT, "data", "actors.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("local actors.json synced")


if __name__ == "__main__":
    main()
