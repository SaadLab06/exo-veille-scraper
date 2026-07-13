# -*- coding: utf-8 -*-
"""Backfill 'Page produits/catalogue' on Acteurs and 'Lien produit' on Produits
for the original brands, from researched + verified URLs. Update-only (no deletes).

Run: python scripts/backfill_urls.py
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
    data = json.load(open(os.path.join(ROOT, "data", "_backfill_urls.json"), encoding="utf-8"))
    api = Api(PAT)
    acteurs = api.table(BASE, "Acteurs")
    produits = api.table(BASE, "Produits")

    name_to_id = {r["fields"].get("Nom"): r["id"] for r in acteurs.all(fields=["Nom"])}

    # 1) Acteurs.Page produits/catalogue
    actor_updates = []
    for d in data:
        rid = name_to_id.get(d["brand"])
        if rid and d.get("products_page"):
            actor_updates.append({"id": rid, "fields": {"Page produits/catalogue": d["products_page"]}})
    for i in range(0, len(actor_updates), 10):
        acteurs.batch_update(actor_updates[i:i + 10], typecast=True)
    print("Acteurs products_page updated:", len(actor_updates))

    # 2) Produits.Lien produit  (match by Name + Marque brand id)
    link_map = {}
    for d in data:
        bid = name_to_id.get(d["brand"])
        if not bid:
            continue
        for p in d.get("products", []):
            if p.get("url"):
                link_map[(p["name"], bid)] = p["url"]

    prod_updates = []
    for r in produits.all(fields=["Name", "Marque", "Lien produit"]):
        if r["fields"].get("Lien produit"):
            continue
        name = r["fields"].get("Name")
        for bid in r["fields"].get("Marque", []):
            if (name, bid) in link_map:
                prod_updates.append({"id": r["id"], "fields": {"Lien produit": link_map[(name, bid)]}})
                break
    for i in range(0, len(prod_updates), 10):
        produits.batch_update(prod_updates[i:i + 10], typecast=True)
    print("Produits Lien produit updated:", len(prod_updates))

    # 3) local actors.json products_page sync
    actors = json.load(open(os.path.join(ROOT, "data", "actors.json"), encoding="utf-8"))
    page_by_brand = {d["brand"]: d.get("products_page") for d in data if d.get("products_page")}
    for a in actors:
        if a["canonical_name"] in page_by_brand and not a.get("products_page"):
            a["products_page"] = page_by_brand[a["canonical_name"]]
    json.dump(actors, open(os.path.join(ROOT, "data", "actors.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("local actors.json synced")


if __name__ == "__main__":
    main()
