"""Repeated Meta deliveries must not start parallel chains of retries."""
import json
import time

from .hunter import (
    DUPLICATE, FAILED, MAX_ATTEMPTS, PENDING, SALES_NEW_STATUS_ID,
    SALES_PIPELINE_ID, SENT, WriteResult, normalize_phone,
)


async def _phone_check(phone):
    from ..crm.parallel import runtime
    from ..crm.parallel.duplicates import digits, phone_index

    if not runtime.enabled():
        return None
    try:
        contacts, deals = await phone_index(await runtime.get_store(), None)
        key = digits(phone)
        if len(contacts.get(key, ())) > 1 or len(deals.get(key, ())) > 1:
            return "ambiguous_phone"
    except Exception:
        return "phone_check_failed"
    return None


async def _hold(writer, candidate, phone, reason, attempts, prior):
    if prior:
        return prior
    from src.time_utils import get_local_now
    from .hunter import identity_keys

    state = "review" if reason == "ambiguous_phone" or candidate.require_sender_match else PENDING
    await writer._log(candidate, identity_keys(candidate)[0],
                      (candidate.name or "").strip() or "Nomsiz", phone, state,
                      None, reason, get_local_now().date().isoformat(), attempts)
    return WriteResult(False, state, error=reason)


async def submit_checked(writer, candidate, attempts=1):
    from ..crm.amocrm.phone_lookup import PhoneLookupError, checked_writes

    prior = None
    phone = normalize_phone(candidate.phone)
    if candidate.source == "meta_lead_ads" and candidate.external_id:
        if attempts == 1:
            prior = await prior_result(writer, candidate)
            if prior and prior.state != "review":
                return prior
        reason = await _phone_check(phone) if phone else None
        if reason:
            return await _hold(writer, candidate, phone, reason, attempts, prior)
    with checked_writes():
        try:
            return await writer._submit(candidate, attempts=attempts)
        except PhoneLookupError as exc:
            return await _hold(writer, candidate, phone, exc.reason, attempts, prior)


async def existing_target(writer, candidate, phone, known, is_dm):
    import asyncio
    from ..crm.amocrm.phone_lookup import PhoneLookupError, verify_known
    from .hunter import _CLOSED_STATUSES, _SALES_ONLY_SOURCES

    client = writer.amocrm
    current = None
    if known is not None:
        lead = await client.get_lead(known)
        if lead is None and not is_dm:
            return None, "lead_check_failed"
        if lead is not None:
            status = lead.get("status_id")
            if (type(lead.get("id")) is not int or lead["id"] != known or lead.get("is_deleted")
                    or type(status) is not int or status <= 0):
                raise PhoneLookupError
            if status not in _CLOSED_STATUSES:
                current = known
    if phone and hasattr(client, "find_active_lead_by_phone"):
        args = (SALES_PIPELINE_ID,) if candidate.source in _SALES_ONLY_SOURCES else ()
        active = await asyncio.to_thread(client.find_active_lead_by_phone, phone, *args)
        if current is not None:
            sender = candidate.external_id or ""
            confirmed = (not active and sender.startswith(("tg:", "ig:")) and bool(sender[3:])
                         and await writer._known_lead([f"ext:{sender}"]) == current
                         and await writer._known_lead([f"phone:{phone}"]) in (None, current))
            verify_known(current, active, phone, confirmed)
        if active and active.get("id"):
            return int(active["id"]), None
    return current, None


async def prior_result(writer, candidate):
    if (candidate.username or candidate.require_sender_match
            or not candidate.external_id.startswith("leadgen:") or not candidate.external_id[8:].strip()):
        return None
    rows = await writer._sql(
        """SELECT state,error,lead_id,kind,name,phone,note,custom_fields,attempts
           FROM hunter_candidates WHERE source=? AND external_id=?
           ORDER BY id DESC LIMIT 1""",
        [candidate.source, candidate.external_id],
    )
    if not rows:
        return None
    row = rows[0]
    confirmed = row["state"] in (SENT, DUPLICATE) and (row["lead_id"] or 0) > 0
    exhausted = (row["state"] == FAILED and row["error"] == "amocrm_rejected"
                 and row["attempts"] >= MAX_ATTEMPTS and row["phone"])
    no_channel = row["state"] == FAILED and row["error"] == "no_contact_channel"
    if not (confirmed or exhausted or no_channel or row["state"] in (PENDING, "review")):
        return None
    # A corrected submission must remain eligible even after a previous failure.
    if (row["kind"] != candidate.kind or row["phone"] != normalize_phone(candidate.phone)
            or row["name"] != ((candidate.name or "").strip() or "Nomsiz")
            or row["note"] != candidate.note
            or json.loads(row["custom_fields"] or "null") != (candidate.custom_fields or None)):
        return None
    if exhausted:
        from ..crm.parallel.intake import unresolved

        payload = dict(name=row["name"], phone=row["phone"], price=0,
                       pipeline_id=SALES_PIPELINE_ID, status_id=SALES_NEW_STATUS_ID,
                       custom_fields=candidate.custom_fields)
        if not await unresolved(payload):
            return None
    if confirmed:
        # The scheduler may have succeeded before the delivery checkpoint was saved.
        return WriteResult(True, row["state"], row["lead_id"], replayed=True)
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
