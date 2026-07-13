"""Read/write actors.json, unconfirmed.json, and run snapshots."""
from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime

from src.models import Actor, RunSnapshot

DATA_DIR = Path("data")
ACTORS_FILE = DATA_DIR / "actors.json"
UNCONFIRMED_FILE = DATA_DIR / "unconfirmed.json"
RUNS_DIR = DATA_DIR / "runs"


def _ensure_dirs():
    DATA_DIR.mkdir(exist_ok=True)
    RUNS_DIR.mkdir(exist_ok=True)


def load_actors() -> list[Actor]:
    _ensure_dirs()
    if not ACTORS_FILE.exists():
        return []
    data = json.loads(ACTORS_FILE.read_text(encoding="utf-8"))
    return [Actor.model_validate(a) for a in data]


def save_actors(actors: list[Actor]) -> None:
    _ensure_dirs()
    ACTORS_FILE.write_text(
        json.dumps([a.model_dump(mode="json") for a in actors], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_unconfirmed() -> list[Actor]:
    _ensure_dirs()
    if not UNCONFIRMED_FILE.exists():
        return []
    data = json.loads(UNCONFIRMED_FILE.read_text(encoding="utf-8"))
    return [Actor.model_validate(a) for a in data]


def save_unconfirmed(actors: list[Actor]) -> None:
    _ensure_dirs()
    UNCONFIRMED_FILE.write_text(
        json.dumps([a.model_dump(mode="json") for a in actors], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def save_run_snapshot(snapshot: RunSnapshot) -> None:
    _ensure_dirs()
    data = snapshot.model_dump(mode="json")
    # timestamped file
    ts = snapshot.started_at.strftime("%Y-%m-%dT%H-%M-%S")
    run_file = RUNS_DIR / f"{ts}_run.json"
    run_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # latest.json for deterministic AC checks
    latest_file = RUNS_DIR / "latest.json"
    latest_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_seeds() -> tuple[list[str], list[dict]]:
    """Returns (source_urls, known_actors_dicts)."""
    seeds_file = DATA_DIR / "seeds.json"
    data = json.loads(seeds_file.read_text(encoding="utf-8"))
    return data["source_urls"], data["known_actors"]
