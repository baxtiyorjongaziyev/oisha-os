"""Repeated Meta deliveries must not start parallel chains of retries."""
import json

from .hunter import FAILED, PENDING, WriteResult, normalize_phone


async def prior_failure(writer, candidate):
    if candidate.username or not candidate.external_id.startswith("leadgen:"):
        return None
    rows = await writer._sql(
        """SELECT state,error,lead_id,kind,name,phone,note,custom_fields
           FROM hunter_candidates WHERE source=? AND external_id=?
           ORDER BY id DESC LIMIT 1""",
        [candidate.source, candidate.external_id],
    )
    if not rows:
        return None
    row = rows[0]
    if row["state"] != PENDING and not (
        row["state"] == FAILED and row["error"] == "no_contact_channel"
    ):
        return None
    # A corrected submission must remain eligible even after a previous failure.
    if (row["kind"] != candidate.kind or row["phone"] != normalize_phone(candidate.phone)
            or row["name"] != ((candidate.name or "").strip() or "Nomsiz")
            or row["note"] != candidate.note
            or json.loads(row["custom_fields"] or "null") != (candidate.custom_fields or None)):
        return None
    return WriteResult(False, row["state"], row["lead_id"], row["error"])
