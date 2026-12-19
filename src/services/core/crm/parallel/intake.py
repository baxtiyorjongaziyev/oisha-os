"""Persist the accepted lead before any remote contact or deal creation."""
from contextvars import ContextVar
import hashlib
import json
import logging
import time

from . import runtime
from .remote import AmoRemote


# asyncio.to_thread copies context, so the synchronous phone writer can
# report a definite rejection to its caller without sharing unrelated requests.
_outcome = ContextVar("lead_outcome", default=None)


def mark_lookup_failed():
    """Only the pre-write contact lookup may signal that no POST has run."""
    outcome = _outcome.get()
    if outcome is not None:
        outcome["rejected"] = True
        return True
    return False


def lookup_failed():
    if mark_lookup_failed():
        raise ContactLookupUnavailable("Contact lookup failed before publication")


class ContactLookupUnavailable(RuntimeError):
    pass


async def needs_separate_confirmation(phone, owner):
    """Only visible matches can affect what the caller sees."""
    if not runtime.enabled():
        return False
    from ..seller_field import SELLER_FIELD_ID
    from .duplicates import digits, phone_index
    from .reports import mirror_fresh

    scope = (SELLER_FIELD_ID, owner) if owner is not None else None
    try:
        store = await runtime.get_store()
        if not await mirror_fresh(store, ("contacts", "leads")):
            return True
        contacts, _ = await phone_index(store, scope)
        return bool(contacts.get(digits(phone)))
    except Exception as exc:
        logging.getLogger(__name__).warning("Manual CRM check unavailable: %s", type(exc).__name__)
        return True


def separate_contact_created():
    # If the subsequent deal is rejected, a retry would create a second contact.
    outcome = _outcome.get()
    if outcome is not None:
        outcome["contact_created"] = True


def rejected(status):
    outcome = _outcome.get()
    if outcome is not None and status in (400, 401, 403, 404, 422, 429):
        outcome["rejected"] = True


def _identify(payload):
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest(), raw


async def unresolved(payload):
    """Read the exact publish reservation without claiming it or issuing a remote request."""
    if not runtime.writable():
        return False
    store = await runtime.get_store()
    fingerprint, _ = _identify(payload)
    rows = await store.sql(
        """SELECT 1 FROM parallel_crm_intake WHERE fingerprint=?
           AND state='uncertain' AND remote_id IS NULL""", [fingerprint],
    )
    return bool(rows)


async def reserve(store, payload):
    fingerprint, raw = _identify(payload)
    now = int(time.time())
    rows = await store.sql(
        """INSERT INTO parallel_crm_intake(fingerprint,payload,state,created_at)
           VALUES(?,?,'sending',?)
           ON CONFLICT(fingerprint) DO UPDATE SET payload=excluded.payload,
             state='sending',created_at=excluded.created_at,remote_id=NULL
           WHERE state='rejected' OR (state='verified' AND created_at < ?) RETURNING fingerprint""",
        [fingerprint, raw, now, now - 300])
    if rows:
        return fingerprint, None
    prior = await store.sql(
        "SELECT remote_id FROM parallel_crm_intake WHERE fingerprint=?", [fingerprint])
    return None, prior[0]["remote_id"]


class ManualIntakeReplay(RuntimeError):
    """Do not expose an earlier deal or publish a second operator note."""


async def accept(client, payload, create, *, manual=False):
    if not runtime.writable():
        return await create()
    store = await runtime.get_store()
    key, existing = await reserve(store, payload)
    if not key:
        if manual:
            raise ManualIntakeReplay
        return existing
    remote_id = None
    state = "uncertain"
    outcome = {}
    token = _outcome.set(outcome)
    try:
        remote_id = await create()
        if remote_id:
            actual = await AmoRemote(client).lead(remote_id)
            if actual["id"] != remote_id:
                raise ValueError("Lead identity mismatch")
            await store.upsert("leads", actual, int(time.time()))
            state = "verified"
    except Exception as exc:
        logging.getLogger(__name__).warning("Lead intake requires review: %s", type(exc).__name__)
        if not remote_id:
            raise
    finally:
        _outcome.reset(token)
        if not remote_id and outcome.get("rejected") and not outcome.get("contact_created"):
            state = "rejected"
        await store.sql(
            """UPDATE parallel_crm_intake SET state=?,remote_id=?,
               payload=CASE WHEN ?='verified' THEN '{}' ELSE payload END
               WHERE fingerprint=? AND state='sending'""", [state, remote_id, state, key])
        runtime.wake()
    return remote_id


async def review_counts(store):
    """Only counts leave the DB. An interrupted publish must never be replayed here."""
    try:
        rows = await store.sql(
            """SELECT CASE WHEN i.state='verified' THEN 'missing_lead' ELSE i.state END AS category,
                      COUNT(*) AS total
               FROM parallel_crm_intake i
               LEFT JOIN parallel_crm_entities l ON l.kind='leads' AND l.id=i.remote_id
               WHERE i.state IN ('uncertain','rejected')
                  OR (i.state='sending' AND i.created_at<=?)
                  OR (i.state='verified' AND l.id IS NULL)
               GROUP BY category""", [int(time.time()) - 900])
        return {r["category"]: r["total"] for r in rows}
    except Exception as exc:
        logging.getLogger(__name__).warning("CRM intake check failed: %s", type(exc).__name__)
        return None


async def meta_delivery_review(store):
    """Keep unresolved events visible after 24 hours without exposing form or customer data."""
    try:
        rows = await store.sql(
            """WITH unresolved AS (
                SELECT MAX(id) AS last_id, MIN(created_at) AS first_seen, MAX(changed_at) AS last_seen
                FROM hunter_candidates
                WHERE source='meta_lead_ads' AND external_id GLOB 'leadgen:?*'
                GROUP BY external_id
                HAVING MAX(CASE WHEN state IN ('sent','duplicate') AND lead_id>0
                                THEN 1 ELSE 0 END)=0
            )
            SELECT CASE WHEN r.last_seen>=? THEN 'recent' ELSE 'older' END AS period,
                   MIN(r.first_seen) AS oldest,
                   CASE WHEN h.error='no_contact_channel' THEN 'no_channel'
                        WHEN h.error='ambiguous_phone' THEN 'ambiguous'
                        WHEN h.state='failed' THEN 'failed'
                        ELSE 'pending' END AS category, COUNT(*) AS total
            FROM unresolved r JOIN hunter_candidates h ON h.id=r.last_id
            GROUP BY period, category""",
            [int(time.time()) - 86400],
        )
        review = {"recent": {}, "older": {}}
        for row in rows:
            review[row["period"]][row["category"]] = row["total"]
        review["oldest_at"] = min((row["oldest"] for row in rows), default=None)
        return review
    except Exception as exc:
        logging.getLogger(__name__).warning("Meta delivery review failed: %s", type(exc).__name__)
        return None


async def meta_receipts(store):
    """Match exact Meta IDs for review only. No customer fields or external keys leave SQL."""
    from src.services.core.instagram.leadgen_custom_fields import FIELD_META_LEAD_ID
    from .reports import mirror_fresh

    rows = await store.sql(
        """WITH unresolved AS (
             SELECT external_id,MIN(id) receipt,MAX(id) last_id,MIN(created_at) first_seen
             FROM hunter_candidates
             WHERE source='meta_lead_ads' AND external_id GLOB 'leadgen:?*'
             GROUP BY external_id
             HAVING MAX(CASE WHEN state IN ('sent','duplicate') AND lead_id>0
                             THEN 1 ELSE 0 END)=0
             ORDER BY first_seen,receipt LIMIT 51
           ), matches AS (
             SELECT u.receipt,COUNT(DISTINCT m.id) AS deals
             FROM parallel_crm_entities m, json_each(m.payload,'$.custom_fields_values') f,
                  json_each(f.value,'$.values') v
             JOIN unresolved u ON u.external_id='leadgen:'||trim(CAST(json_extract(v.value,'$.value') AS TEXT))
             WHERE m.kind='leads' AND NOT COALESCE(json_extract(m.payload,'$.is_deleted'),0)
               AND json_extract(f.value,'$.field_id')=?
               AND json_type(v.value,'$.value') IN ('text','integer')
             GROUP BY u.receipt
           )
           SELECT u.receipt,u.first_seen,COALESCE(matches.deals,0) AS deals,
                  CASE WHEN h.error='no_contact_channel' THEN 'no_channel'
                       WHEN h.error='ambiguous_phone' THEN 'ambiguous'
                       WHEN h.state='failed' THEN 'failed' ELSE 'pending' END AS reason
           FROM unresolved u JOIN hunter_candidates h ON h.id=u.last_id
           LEFT JOIN matches ON matches.receipt=u.receipt
           ORDER BY u.first_seen,u.receipt""", [FIELD_META_LEAD_ID],
    )
    return {"items": [dict(r) for r in rows[:50]], "more": len(rows) > 50,
            "fresh": await mirror_fresh(store, ("leads",))}
