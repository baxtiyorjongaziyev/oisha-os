"""Persist the accepted lead before any remote contact or deal creation."""
import hashlib
import json
import logging
import time

from . import runtime
from .remote import AmoRemote


async def reserve(store, payload):
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(raw.encode()).hexdigest()
    now = int(time.time())
    rows = await store.sql(
        """INSERT INTO parallel_crm_intake(fingerprint,payload,state,created_at)
           VALUES(?,?,'sending',?)
           ON CONFLICT(fingerprint) DO UPDATE SET payload=excluded.payload,
             state='sending',created_at=excluded.created_at,remote_id=NULL
           WHERE state='verified' AND created_at < ? RETURNING fingerprint""",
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
        await store.sql(
            """UPDATE parallel_crm_intake SET state=?,remote_id=?,
               payload=CASE WHEN ?='verified' THEN '{}' ELSE payload END
               WHERE fingerprint=? AND state='sending'""", [state, remote_id, state, key])
        runtime.wake()
    return remote_id
