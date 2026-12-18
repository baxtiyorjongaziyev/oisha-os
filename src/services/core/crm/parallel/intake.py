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


def rejected(status):
    outcome = _outcome.get()
    if outcome is not None and status in (400, 401, 403, 404, 422, 429):
        outcome["rejected"] = True


async def reserve(store, payload):
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(raw.encode()).hexdigest()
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


async def accept(client, payload, create):
    if not runtime.writable():
        return await create()
    store = await runtime.get_store()
    key, existing = await reserve(store, payload)
    if not key:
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
        if not remote_id and outcome.get("rejected"):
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
            """SELECT state, COUNT(*) AS total FROM parallel_crm_intake
               WHERE state IN ('uncertain','rejected')
                  OR (state='sending' AND created_at<=?)
               GROUP BY state
               UNION ALL
               SELECT 'missing_lead', COUNT(*) FROM parallel_crm_intake i
               WHERE i.state='verified' AND NOT EXISTS (
                   SELECT 1 FROM parallel_crm_entities l
                   WHERE l.kind='leads' AND l.id=i.remote_id
               )
               HAVING COUNT(*) > 0""", [int(time.time()) - 900])
        return {r["state"]: r["total"] for r in rows}
    except Exception as exc:
        logging.getLogger(__name__).warning("CRM intake check failed: %s", type(exc).__name__)
        return None
