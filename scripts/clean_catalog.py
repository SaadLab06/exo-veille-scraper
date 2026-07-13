# -*- coding: utf-8 -*-
"""Clean the exoskeleton actors list.

- Remove non-exoskeleton companies (defense primes, energy harvesters, FES, etc.)
- Merge duplicate entries (legal name vs short name) into one canonical brand
- Attach the exoskeleton products of each brand (reliability proof)
- Add HMT (France), which was missing
- Fix country/segment data-quality issues found during product research

Outputs data/actors.cleaned.json (the cleaned dataset) and prints a report.
Run: python scripts/clean_catalog.py
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "actors.json")
OUT = os.path.join(ROOT, "data", "actors.cleaned.json")

MEDICAL = "Médical"  # "Médical" without relying on console encoding
INDUSTRIAL = "Industriel B2B"
LOMBAR = "Passif lombaire"
PUBLIC = "Grand public"

# ---------------------------------------------------------------------------
# A. REMOVE — not exoskeleton manufacturers or resellers
# ---------------------------------------------------------------------------
REMOVE = {
    "Thales Group": "Defense electronics; no exoskeleton product (boss-confirmed).",
    "Elbit Systems Ltd.": "Defense systems; no exoskeleton product.",
    "Northrop Grumman": "Aerospace/defense; no exoskeleton product.",
    "Rheinmetall AG": "Defense/automotive; no exoskeleton product.",
    "QinetiQ": "Defense R&D; no current exoskeleton product.",
    "BAE Systems PLC": "Defense; no exoskeleton product.",
    "Saab AB": "Defense/aerospace; no exoskeleton product.",
    "Aselsan A.S": "Defense electronics; no exoskeleton product.",
    "General Dynamic Corporation": "Defense; no exoskeleton product.",
    "General Electric": "No current exoskeleton product (1960s Hardiman was a defunct prototype).",
    "Bionic Power": "PowerWalk is a knee-mounted kinetic energy harvester, not an exoskeleton.",
    "Bioness Inc. (Bioventus)": "Functional electrical stimulation (FES) devices, not exoskeletons.",
    "RoboGolfPro": "Powered golf-swing training robot (held, not worn), not an exoskeleton.",
}

# ---------------------------------------------------------------------------
# B. MERGE — alias (as it appears in actors.json) -> canonical brand name
# ---------------------------------------------------------------------------
MERGE = {
    "Ekso Bionics Holdings Inc.": "Ekso Bionics",
    "Sarcos Robotics": "Sarcos",
    "Sarcos Technology & Robotics Corporation": "Sarcos",
    "German Bionic Systems GmbH": "German Bionic",
    "ReWalk": "Lifeward",
    "ReWalk Robotics": "Lifeward",
    "Lifeward Ltd.": "Lifeward",
    "Ottobock SE & Co. KGaA": "Ottobock",
    "Parker Hannifin": "Indego",
    "Parker Hannifin Corporation": "Indego",
    "Hyundai Motor Company": "Hyundai",
    "Hyundai Motor Group Robotics LAB": "Hyundai",
    "Samsung (GEMS Hip)": "Samsung",
    "Panasonic Corporation": "Panasonic",
    "ActiveLink": "Panasonic",
    "ActiveLink (Panasonic Corporation)": "Panasonic",
    "Bioservo Technologies AB": "Bioservo",
    "Ironhand": "Bioservo",
    "Fourier Rehab": "Fourier Intelligence",
    "Hypershell (Omega)": "Hypershell",
    "Gogoa Mobility Robots SL": "Gogoa",
    "Laevo Exoskeletons": "Laevo",
    "Lockheed Martin Corporation": "Lockheed Martin",
    "NX Robotic": "NX Robotic Rehabilitation",
    "Vigx": "Kenqing",
    "KineteK": "Wearable Robotics SRL",
    "DIH Medical": "Hocoma",
}

# ---------------------------------------------------------------------------
# C. PRODUCTS + meta overrides per canonical brand
#    products: known exoskeleton models. meta overrides correct country/segments.
# ---------------------------------------------------------------------------
CATALOG: dict[str, dict] = {
    "Auxivo": {"products": ["LiftSuit", "DeltaSuit", "CarrySuit", "ChairlessSuit", "EduExo"]},
    "Crimson Dynamics": {"products": ["CDYS (shoulder)", "CDYB (back)", "CDYB-Fit"],
                          "country": "CN", "segments": [INDUSTRIAL],
                          "official_site": "https://www.c-dyn.com/en/"},
    "Ekso Bionics": {"products": ["EksoNR", "Ekso EVO", "EksoUE", "EksoZeroG"]},
    "Wandercraft": {"products": ["Atalante", "Atalante X", "Personal Exoskeleton (Eve)"]},
    "Comau": {"products": ["MATE", "MATE-XT", "MATE-XB"]},
    "ExoAtlet": {"products": ["ExoAtlet I", "ExoAtlet II", "ExoAtlet Bambini"]},
    "ABLE Human Motion": {"products": ["ABLE Exoskeleton"]},
    "SuitX": {"products": ["Phoenix", "MAX (backX, legX, shoulderX)", "IX BACK", "IX SHOULDER"],
              "note_extra": "Acquired by Ottobock."},
    "Ottobock": {"products": ["Paexo Shoulder", "Paexo Back", "Paexo Thumb", "Paexo Neck", "Paexo Soft Back"]},
    "Cyberdyne": {"products": ["HAL Lower Limb", "HAL Lumbar Type", "HAL Single Joint"]},
    "Sarcos": {"products": ["Guardian XO", "Guardian XM"]},
    "German Bionic": {"products": ["Cray X", "Apogee", "Apogee+", "Exia"]},
    "Skelex": {"products": ["Skelex 360", "Skelex 360-XFR"]},
    "Noonee": {"products": ["Chairless Chair", "Chairless Chair 2.0"]},
    "Indego": {"products": ["Indego Personal", "Indego Therapy"],
               "note_extra": "Lower-limb exoskeleton formerly commercialized by Parker Hannifin."},
    "Fourier Intelligence": {"products": ["ExoMotus X2", "ExoMotus M4"], "country": "CN"},
    "Rex Bionics": {"products": ["REX", "REX P"]},
    "Hocoma": {"products": ["Lokomat", "Andago", "Armeo Power", "Erigo"],
               "note_extra": "Part of DIH Group."},
    "Bionik Laboratories": {"products": ["ARKE", "InMotion ARM", "InMotion WRIST"]},
    "Myomo": {"products": ["MyoPro", "MyoPro 2", "MyoPro 2+"]},
    "Agade SRL": {"products": ["Agadexo Shoulder", "Agadexo Lowback"], "country": "IT",
                  "official_site": "https://agade-exoskeletons.com/"},
    "Againer": {"products": ["Againer (ski/snowboard knee exoskeleton)"], "country": "LV",
                "segments": [PUBLIC], "note_extra": "Passive knee exoskeleton for skiing/snowboarding."},
    "Angel Robotics": {"products": ["WalkON Suit", "Angel Legs M20", "Angel Suit H10"]},
    "AstroShell": {"products": ["Alpha 1", "Alpha 1 Pro"], "country": "US", "segments": [PUBLIC],
                   "official_site": "https://astroshell.ai/",
                   "note_extra": "Consumer outdoor/hiking exoskeleton."},
    "Buffalo Robot": {"products": ["AIDER", "AIDER For Children"], "country": "CN",
                      "official_site": "http://www.buffalo-robot.com"},
    "Digity": {"products": ["ARTUS (passive finger exoskeleton)"], "country": "DE",
               "official_site": "https://www.digity.de/"},
    "HeroWear": {"products": ["Apex", "Apex 2"]},
    "Humotech": {"products": ["Caplex System", "Caplex EXO ankle exoskeleton"], "segments": [MEDICAL],
                 "note_extra": "Research/emulation hardware vendor; exoskeletons are for R&D."},
    "Hypershell": {"products": ["Go X", "Pro X", "Carbon X", "Ultra S", "Max S", "Pro S"], "country": "CN",
                   "official_site": "https://hypershell.tech"},
    "Kenqing": {"products": ["Pi", "VIGX π", "VIGX π Plus"], "country": "CN",
                "official_site": "https://www.kenqingkeji.com/?l=en",
                "note_extra": "Consumer brand 'Vigx' belongs to Kenqing."},
    "NextStep Robotics": {"products": ["AMBLE"]},
    "NX Robotic Rehabilitation": {"products": ["NX A3-M", "NX-A3", "AE-Mini"], "country": "CN",
                                  "official_site": "https://www.nxrehab.com",
                                  "note_extra": "Guangzhou Yikang Medical (China), not India."},
    "Proteso": {"products": ["Movi"], "country": "IT", "official_site": "https://www.proteso.it/"},
    "SEEPPO": {"products": ["AwalkHS-N", "AwalkHS-L", "AwalkHS-P"], "country": "CN",
               "official_site": "https://en.shipengexo.com/",
               "note_extra": "Guangzhou Shipeng Technology (China), not Slovakia."},
    "Technaid": {"products": ["Exo-H3"], "official_site": "https://www.technaid.com/"},
    "Tyromotion": {"products": ["LEXO"], "note_extra": "LEXO is the gait exoskeleton; other products are rehab robots."},
    "Festool": {"products": ["ExoActive (EXO 18 HPC) shoulder exoskeleton"], "country": "DE",
                "segments": [INDUSTRIAL], "note_extra": "Active shoulder exoskeleton developed with exoIQ."},
    "Arc'teryx": {"products": ["MO"], "note_extra": "Powered hiking exoskeleton developed with Skip."},
    "ARMASTEC PTE. LTD": {"products": ["AireLevate"], "official_site": "https://www.armastec.com/",
                          "segments": [LOMBAR, INDUSTRIAL]},
    "RoboCT": {"products": ["UGO", "KidGo", "Loadlift"], "country": "CN",
               "segments": [MEDICAL, INDUSTRIAL],
               "official_site": "https://exoskeleton.roboct.com"},
    "REEV SAS": {"products": ["DREEVEN (motorized knee orthosis)", "REEV SENSE"], "country": "FR",
                 "official_site": "https://reev.care/"},
    "IUVO": {"products": ["MATE-XT", "MATE-XB"], "country": "IT", "official_site": "https://www.iuvo.company/",
             "note_extra": "Comau/Ossur JV co-developing the MATE line."},
    "Sumbu": {"products": ["Exo-S3", "Exo-S3 Pro", "Exo-S3 Ultra"], "country": "CN", "segments": [PUBLIC],
              "official_site": "https://www.sumbu.tech"},
    "OYMotion Technology": {"products": ["OHand (bionic hand)", "Neuro-rehabilitation exoskeleton"], "country": "CN",
                            "note_extra": "Core business is EMG sensors / bionic hands; has a neuro-rehab exoskeleton."},
    "ULS Robotics": {"products": ["MAPS-Y", "HEMS-L", "HEMS-GS", "BES-P", "Viatrix"], "country": "CN",
                     "official_site": "https://ulsrobotics.com"},
    "Wearable Robotics SRL": {"products": ["ALEx RS", "ALEx S"], "country": "IT",
                              "official_site": "https://wearable-robotics.com/",
                              "note_extra": "KineteK is its division/brand."},
    "Rehab Technologies IIT-INAIL": {"products": ["TWIN", "Float"], "country": "IT",
                                     "official_site": "https://rehab.iit.it/"},
    "Svaya Robotics": {"products": ["Soldier exoskeleton (DRDO/DEBEL demonstrator)"], "country": "IN",
                       "note_extra": "Core business cobots/humanoids; exoskeleton is a defence demonstrator."},
    "B-Temia": {"products": ["Keeogo", "Keeogo Dream", "Dermoskeleton"]},
    "Laevo": {"products": ["Laevo V2", "Laevo FLEX"]},
    "Levitate Technologies, Inc.": {"products": ["Airframe", "Airframe Flex"]},
    "Gogoa": {"products": ["HANK", "BELK", "BIKE"]},
    "RB3D SAS": {"products": ["Hercule", "ExoPush", "Exoviti"], "country": "FR",
                 "official_site": "https://www.rb3d.com/"},
    "Lockheed Martin": {"products": ["ONYX", "FORTIS", "HULC"], "segments": [INDUSTRIAL]},
    "Hyundai": {"products": ["VEX", "CEX", "MEX", "X-ble Shoulder", "X-ble MEX"]},
    "Samsung": {"products": ["GEMS-H", "GEMS-K", "GEMS-A", "Bot Fit"]},
    "Panasonic": {"products": ["ATOUN Model Y", "ATOUN Model A", "Power Loader"],
                  "note_extra": "ATOUN/ActiveLink is the Panasonic exoskeleton subsidiary."},
    "Honda": {"products": ["Walking Assist Device", "Stride Management Assist", "Bodyweight Support Assist"]},
    "Toyota": {"products": ["Welwalk WW-2000"]},
    "Bioservo": {"products": ["Ironhand", "SEM Glove"]},
    "Exhauss": {"products": ["Exhauss Stronger", "Exhauss Cine"], "country": "FR",
                "official_site": "https://exhauss.com/"},
    "Mawashi": {"products": ["UPRISE", "UPLIFT"], "official_site": "https://mawashi.ca/"},
    "Innophys": {"products": ["Muscle Suit Every", "Muscle Suit GS"]},
    "Rehab-Robotics Co. Ltd.": {"products": ["Hand of Hope"]},
    "Lifeward": {"products": ["ReWalk Personal 6.0", "ReStore", "ReBoot"], "country": "IL",
                 "note_extra": "Formerly ReWalk Robotics; renamed Lifeward in 2024."},
    "Seismic Powered Clothing": {"products": ["Powered Suit (soft exosuit)"], "segments": [PUBLIC, MEDICAL],
                                 "note_extra": "Markets as 'powered clothing'; functions as a soft exosuit."},
    "Skip": {"products": ["MO"], "country": "US",
             "note_extra": "Exoskeleton startup behind the Arc'teryx MO."},
}

# ---------------------------------------------------------------------------
# D. ADD — brands missing from the list
# ---------------------------------------------------------------------------
ADD = [
    {
        "canonical_name": "HMT",
        "aliases": ["HMT France", "Human Mechanical Technologies"],
        "country": "FR",
        "segments": [LOMBAR, INDUSTRIAL],
        "official_site": "https://hmt-france.com/",
        "products_page": "https://hmt-france.com/",
        "social": {"linkedin": None, "instagram": None, "youtube": None, "twitter": None},
        "ecommerce_platform": None,
        "fr_distributor_status": "Oui",
        "fr_distributor_name": "HMT (fabricant français)",
        "sources": [{"url": "https://exoskeletonreport.com/brand/hmt/",
                     "snippet": "HMT supports organizations of all sizes in their prevention efforts to improve "
                                "working conditions and minimize the risk of occupational diseases."}],
        "confidence_score": 0.8,
        "notes": "Fabricant français (Tarbes) d'exosquelettes passifs de prévention des TMS; intègre aussi "
                 "des produits tiers (Japet.W+, SoftSkin) — fabricant et intégrateur.",
        "products": ["Plum'", "Moon", "Wave", "Light"],
    },
]


def merge_actor(dst: dict, src: dict) -> None:
    """Merge src into dst, preferring existing non-empty values; union lists."""
    for key in ("aliases", "segments", "sources"):
        seen = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in dst.get(key, [])}
        for x in src.get(key, []):
            k = json.dumps(x, sort_keys=True, ensure_ascii=False)
            if k not in seen:
                dst.setdefault(key, []).append(x)
                seen.add(k)
    for key in ("country", "official_site", "products_page", "ecommerce_platform", "fr_distributor_name"):
        if not dst.get(key) and src.get(key):
            dst[key] = src[key]
    # social: fill blanks
    ds, ss = dst.get("social") or {}, src.get("social") or {}
    for k, v in ss.items():
        if v and not ds.get(k):
            ds[k] = v
    dst["social"] = ds
    # fr_distributor_status: prefer a definitive verdict over "à vérifier"
    if dst.get("fr_distributor_status", "").startswith("À") and not src.get("fr_distributor_status", "").startswith("À"):
        dst["fr_distributor_status"] = src["fr_distributor_status"]
    # confidence: keep the max
    dst["confidence_score"] = max(dst.get("confidence_score", 0), src.get("confidence_score", 0))
    # notes: concatenate distinct
    if src.get("notes") and src["notes"] not in (dst.get("notes") or ""):
        dst["notes"] = ((dst.get("notes") or "") + " | " + src["notes"]).strip(" |")


def main() -> None:
    actors = json.load(open(SRC, encoding="utf-8"))
    by_canonical: dict[str, dict] = {}
    removed, merged = [], []

    for a in actors:
        name = a["canonical_name"]
        if name in REMOVE:
            removed.append(name)
            continue
        canonical = MERGE.get(name, name)
        if canonical != name:
            merged.append((name, canonical))
            a.setdefault("aliases", [])
            if name not in a["aliases"]:
                a["aliases"].append(name)
        a["canonical_name"] = canonical
        if canonical in by_canonical:
            merge_actor(by_canonical[canonical], a)
        else:
            by_canonical[canonical] = a

    # Apply catalog products + meta overrides
    for canonical, rec in by_canonical.items():
        meta = CATALOG.get(canonical, {})
        rec["products"] = meta.get("products", [])
        if meta.get("country"):
            rec["country"] = meta["country"]
        if meta.get("segments"):
            rec["segments"] = meta["segments"]
        if meta.get("official_site") and not rec.get("official_site"):
            rec["official_site"] = meta["official_site"]
        if meta.get("note_extra"):
            extra = meta["note_extra"]
            if extra not in (rec.get("notes") or ""):
                rec["notes"] = ((rec.get("notes") or "") + " | " + extra).strip(" |")

    # Add missing brands
    for rec in ADD:
        by_canonical[rec["canonical_name"]] = rec

    cleaned = sorted(by_canonical.values(), key=lambda r: r["canonical_name"].lower())

    # Sanity: every kept actor must have >=1 product
    no_products = [r["canonical_name"] for r in cleaned if not r.get("products")]

    json.dump(cleaned, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    report = {
        "input_count": len(actors),
        "removed_count": len(removed),
        "removed": removed,
        "merged_count": len(merged),
        "merged": merged,
        "added": [r["canonical_name"] for r in ADD],
        "output_count": len(cleaned),
        "actors_without_products": no_products,
    }
    json.dump(report, open(os.path.join(ROOT, "data", "_clean_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("input:", report["input_count"], "-> output:", report["output_count"])
    print("removed:", report["removed_count"], "| merged:", report["merged_count"], "| added:", len(ADD))
    print("WITHOUT PRODUCTS (should be empty):", no_products)


if __name__ == "__main__":
    main()
