"""Airtable sync: upsert confirmed actors and check/create filtered view."""
from __future__ import annotations

import structlog
from typing import Literal

from src.config import settings
from src.models import Actor

log = structlog.get_logger(__name__)

VIEW_NAME = "Opportunités FR"
VIEW_FILTER_FIELD = "Distributeur FR"
VIEW_FILTER_VALUE = "Non"


def _get_table():
    from pyairtable import Api
    api = Api(settings.airtable_pat)
    return api.table(settings.airtable_base_id, settings.airtable_table_acteurs)


def _clean_record(record: dict) -> dict:
    """Remove None values — Airtable treats missing keys as unchanged."""
    return {k: v for k, v in record.items() if v is not None}


async def sync_to_airtable(actors: list[Actor], dry_run: bool = False) -> int:
    """Upsert confirmed actors to Airtable. Returns count of upserted records."""
    if not actors:
        log.warning("no_actors_to_sync")
        return 0

    records = [{"fields": _clean_record(a.to_airtable_dict())} for a in actors]

    if dry_run:
        log.info("dry_run_sync", would_upsert=len(records), sample=[r["fields"] for r in records[:2]])
        return len(records)

    try:
        table = _get_table()
        result = table.batch_upsert(
            records,
            key_fields=["Nom"],
            typecast=True,
        )
        upserted = len(result)
        log.info("airtable_sync_done", upserted=upserted)

        # Attempt to check/create the filtered view
        view_status = check_view(VIEW_NAME)
        log.info("view_status", view=VIEW_NAME, status=view_status)

        return upserted
    except Exception as e:
        log.error("airtable_sync_error", error=str(e))
        raise


def check_view(view_name: str) -> Literal["exists", "manual_step_required"]:
    """Check if a filtered view exists; try to create it via API if not.

    Returns 'exists' if the view is available, 'manual_step_required' otherwise.
    """
    try:
        table = _get_table()
        # pyairtable does not expose a view-creation API directly.
        # Attempt to list views by fetching the table schema via the Meta API.
        base_id = settings.airtable_base_id
        table_id = settings.airtable_table_acteurs

        # Try accessing meta API to check if view exists
        from pyairtable import Api
        api = Api(settings.airtable_pat)

        # Check existing views via the tables endpoint
        try:
            meta = api.base(base_id).tables()
            for t in meta:
                t_name = getattr(t, 'name', None) or (t.get('name') if isinstance(t, dict) else None)
                if t_name == table_id or t_name == "Acteurs":
                    views = getattr(t, 'views', None) or (t.get('views', []) if isinstance(t, dict) else [])
                    for v in views:
                        v_name = getattr(v, 'name', None) or (v.get('name') if isinstance(v, dict) else None)
                        if v_name == view_name:
                            log.info("view_exists", view=view_name)
                            return "exists"
        except Exception as meta_e:
            log.debug("meta_api_error", error=str(meta_e))

        # View not found — log manual step
        log.warning(
            "manual_step_required",
            message=f"Manual step: create filtered view '{view_name}' where {VIEW_FILTER_FIELD} = {VIEW_FILTER_VALUE}",
            view_name=view_name,
            filter_field=VIEW_FILTER_FIELD,
            filter_value=VIEW_FILTER_VALUE,
        )
        return "manual_step_required"

    except Exception as e:
        log.error("check_view_error", error=str(e))
        return "manual_step_required"


# Required Airtable field definitions (PRD section 5.7)
_REQUIRED_FIELDS = [
    {"name": "Nom", "type": "singleLineText"},
    {"name": "Segment", "type": "multipleSelects", "options": {"choices": [
        {"name": "Grand public"}, {"name": "Passif lombaire"},
        {"name": "Industriel B2B"}, {"name": "Medical"},
    ]}},
    {"name": "Pays", "type": "singleLineText"},
    {"name": "Site officiel", "type": "url"},
    {"name": "Page produits/catalogue", "type": "url"},
    {"name": "LinkedIn", "type": "url"},
    {"name": "Instagram", "type": "url"},
    {"name": "YouTube", "type": "url"},
    {"name": "X", "type": "url"},
    {"name": "Plateforme e-commerce", "type": "singleLineText"},
    {"name": "Distributeur FR", "type": "singleSelect", "options": {"choices": [
        {"name": "Oui"}, {"name": "Non"}, {"name": "A verifier"},
    ]}},
    {"name": "Qui", "type": "singleLineText"},
    {"name": "Notes", "type": "multilineText"},
]


async def ensure_acteurs_schema() -> dict:
    """Create missing fields in the Acteurs table via Airtable Meta API.

    Returns dict with keys: created, skipped, failed (lists of field names).
    """
    import httpx as _httpx

    base_id = settings.airtable_base_id
    headers = {
        "Authorization": f"Bearer {settings.airtable_pat}",
        "Content-Type": "application/json",
    }

    async with _httpx.AsyncClient(timeout=15) as client:
        # Get existing fields via Meta API
        resp = await client.get(
            f"https://api.airtable.com/v0/meta/bases/{base_id}/tables",
            headers=headers,
        )
        if resp.status_code != 200:
            log.warning("schema_api_error", status=resp.status_code, body=resp.text[:300])
            return {"created": [], "skipped": [], "failed": list(f["name"] for f in _REQUIRED_FIELDS)}

        data = resp.json()
        acteurs_table_id = None
        existing_field_names: set[str] = set()
        for t in data.get("tables", []):
            if t["name"] == "Acteurs":
                acteurs_table_id = t["id"]
                existing_field_names = {f["name"] for f in t.get("fields", [])}
                break

        if not acteurs_table_id:
            log.error("acteurs_table_not_found")
            return {"created": [], "skipped": [], "failed": list(f["name"] for f in _REQUIRED_FIELDS)}

        log.info("acteurs_existing_fields", table_id=acteurs_table_id, fields=sorted(existing_field_names))

        created: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []

        for field_def in _REQUIRED_FIELDS:
            if field_def["name"] in existing_field_names:
                skipped.append(field_def["name"])
                continue

            create_resp = await client.post(
                f"https://api.airtable.com/v0/meta/bases/{base_id}/tables/{acteurs_table_id}/fields",
                headers=headers,
                json=field_def,
            )
            if create_resp.status_code in (200, 201):
                created.append(field_def["name"])
                log.info("field_created", field=field_def["name"])
            elif create_resp.status_code == 403:
                detail = create_resp.text[:300]
                log.warning("schema_write_forbidden", field=field_def["name"], detail=detail)
                failed.append(field_def["name"])
            else:
                detail = create_resp.text[:300]
                log.warning(
                    "field_create_error",
                    field=field_def["name"],
                    status=create_resp.status_code,
                    detail=detail,
                )
                failed.append(field_def["name"])

    log.info("schema_setup_done", created=created, skipped=skipped, failed=failed)
    return {"created": created, "skipped": skipped, "failed": failed}

