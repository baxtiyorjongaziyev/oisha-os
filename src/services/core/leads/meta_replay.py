"""Repeated Meta deliveries must not start parallel chains of retries."""
import json
import time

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


# Keep history intact. A later delivery may carry corrected contact details.
# Apply the same condition at claim time in case a webhook arrived after selection.
_ELIGIBLE = """
state='pending' AND NOT EXISTS (
    SELECT 1 FROM hunter_candidates newer
    WHERE hunter_candidates.source='meta_lead_ads'
      AND hunter_candidates.external_id GLOB 'leadgen:?*'
      AND newer.source=hunter_candidates.source
      AND newer.external_id=hunter_candidates.external_id
      AND newer.id>hunter_candidates.id
      AND newer.state NOT IN ('busy','limited')
)
"""


async def pending_rows(writer, cutoff, limit):
    return await writer._sql(
        "SELECT * FROM hunter_candidates WHERE " + _ELIGIBLE  # nosec B608 - constant predicate
        + " AND changed_at < ? ORDER BY id LIMIT ?", [cutoff, limit],
    )


async def claim_retry(writer, row_id, state):
    return await writer._sql(
        "UPDATE hunter_candidates SET state=?, changed_at=? WHERE id=? AND "  # nosec B608 - constant predicate
        + _ELIGIBLE + " RETURNING id", [state, int(time.time()), row_id],
    )
