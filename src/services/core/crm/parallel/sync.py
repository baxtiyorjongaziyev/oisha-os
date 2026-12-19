"""Bounded pull and verified write-back; no deletes, creates or workflow side effects."""
from __future__ import annotations

import json
import re
import time
from uuid import uuid4

from src.time_utils import is_quiet_hours

from .schema import RemoteLead, baseline, matches
from .remote import RemoteMissing

# v2: before Dec 16, 2026 full scans of tasks/notes came back empty (204),
# so every kind is fully re-read once after this change.
FULL_KEY = "full_v2_"
# Kinds whose deletions are detected by a complete full scan.
TOMBSTONE_KINDS = ("leads", "contacts", "companies", "tasks", "notes")


class Sync:
    def __init__(self, store, remote, *, writeback=False, clock=time.time,
                 can_dispatch=None, delete_hints=None):
        self.delete_hints = delete_hints if delete_hints is not None else set()
        self.store, self.remote = store, remote
        self.writeback, self.clock = writeback, clock
        self.token = str(uuid4())
        self.can_dispatch = can_dispatch or (lambda: not is_quiet_hours())

    async def renew(self):
        if not await self.store.lease(self.token):
            raise RuntimeError("sync_lease_lost")

    async def bind(self):
        account = await self.remote.account()
        account_id = account.get("id")
        if not isinstance(account_id, int) or account_id <= 0:
            raise ValueError("invalid_account")
        previous = await self.store.meta("account")
        if previous and previous["id"] != account_id:
            raise ValueError("account_changed")
        await self.store.set_meta("account", {
            "id": account_id, "currency": account.get("currency"),
            "source_url": ("https://" + account["subdomain"] + ".amocrm.ru")
            if re.fullmatch(r"[a-z0-9-]+", str(account.get("subdomain", ""))) else None,
        })

    async def _scan_progress(self, kind):
        keys = ["progress_" + kind, FULL_KEY + kind, "cursor_" + kind]
        if kind in ("notes", "contacts"):
            keys.extend(("deleted_leads", "related_refresh_at", "deleted_" + kind))
        meta = await self.store.metadata(keys)
        progress = meta.get("progress_" + kind)
        if progress is not None:
            return progress
        last_full = meta.get(FULL_KEY + kind, 0)
        now = int(self.clock())
        elapsed = now - last_full
        # After a lead disappears, related records may move with their old
        # timestamps. Only a full read can establish which IDs are now absent.
        deleted = meta.get("deleted_leads", {})
        changed = deleted.get("at", 0) if deleted.get("marked") else 0
        refresh = max(changed, meta.get("related_refresh_at", 0))
        scanned = meta.get("deleted_" + kind, {}).get("started_at", last_full)
        if (kind not in self.delete_hints and refresh <= scanned) or elapsed < 3600:
            cursor = meta.get("cursor_" + kind, 0)
            return {"page": 1, "start": 0 if elapsed >= 86400 else cursor, "end": now}

        # Only a trusted full scan may mark missing records. A new event during
        # the checkpoint write must remain queued for the next scan.
        self.delete_hints.discard(kind)
        progress = {"page": 1, "start": 0, "end": now}
        try:
            await self.store.set_meta("progress_" + kind, progress)
        except Exception:
            self.delete_hints.add(kind)
            raise
        return progress

    async def _finish_scan(self, kind, progress):
        updates = {"cursor_" + kind: progress["end"], "progress_" + kind: None}
        if progress["start"] == 0:
            if kind in TOMBSTONE_KINDS:
                result = await self.store.mark_missing(kind, progress["end"])
                at = int(self.clock())
                updates["deleted_" + kind] = {**result, "at": at, "started_at": progress["end"]}
                if kind == "leads" and result.get("marked"):
                    updates["related_refresh_at"] = at
            updates[FULL_KEY + kind] = int(self.clock())
        updates["checked_" + kind] = int(self.clock())
        await self.store.set_metadata(updates)

    async def pull(self, kind, max_pages=20):
        progress = await self._scan_progress(kind)
        for _ in range(max_pages):
            await self.renew()
            rows, more = await self.remote.page(
                kind, progress["page"], progress["start"], progress["end"],
            )
            items = []
            for item in rows:
                # Check before model coercion: a JSON boolean must never overwrite ID 1.
                if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] <= 0:
                    raise ValueError("invalid_entity")
                if kind == "leads":
                    item = RemoteLead.model_validate(item).model_dump()
                items.append(item)
            # Validate the whole page first, then write it in a few statements.
            await self.store.upsert_many(kind, items, int(self.clock()))
            if not more:
                await self._finish_scan(kind, progress)
                return True
            if not rows:
                raise ValueError("empty_page_with_next")
            progress["page"] += 1
            await self.store.set_meta("progress_" + kind, progress)
        return False

    async def dispatch_one(self, operation):
        lead_id, op_id = operation["lead_id"], operation["id"]
        patch, base = json.loads(operation["patch"]), json.loads(operation["base"])
        await self.renew()
        try:
            current = await self.remote.lead(lead_id)
        except RemoteMissing:
            await self.store.transition(op_id, operation["state"], "conflict", "remote_deleted")
            return
        if not await self.store.upsert_for_operation(
                "leads", current, int(self.clock()), op_id, operation["state"]):
            return
        if current.get("is_deleted"):
            await self.store.transition(op_id, operation["state"], "conflict", "remote_deleted")
            return
        live = baseline(current)
        if live["seller_enum"] != base.get("seller_enum"):
            await self.store.transition(op_id, operation["state"], "conflict", "seller_changed")
            return
        if "note" in patch or "task" in patch:
            from .activities import dispatch_activity
            if live != base:
                await self.store.transition(op_id, operation["state"], "conflict", "remote_changed")
                return
            await self.renew()
            return await dispatch_activity(self, operation, current, patch)
        if matches(current, patch):
            await self.store.transition(op_id, operation["state"], "applied", "verified_by_readback")
            return
        if operation["state"] == "uncertain":
            await self.store.transition(op_id, "uncertain", "conflict", "ambiguous_write_review_required")
            return
        if live != base:
            await self.store.transition(op_id, "queued", "conflict", "remote_changed")
            return
        await self.renew()
        if not await self.store.transition(op_id, "queued", "sending"):
            return
        try:
            await self.remote.patch(lead_id, patch)
            actual = await self.remote.lead(lead_id)
            if not await self.store.upsert_for_operation(
                    "leads", actual, int(self.clock()), op_id, "sending"):
                return
            verified = (not actual.get("is_deleted") and matches(actual, patch)
                        and baseline(actual)["seller_enum"] == live["seller_enum"])
            state = "applied" if verified else "conflict"
            reason = "verified_by_readback" if verified else "readback_mismatch"
            await self.store.transition(op_id, "sending", state, reason)
        except Exception:
            await self.store.transition(op_id, "sending", "uncertain", "write_outcome_unknown")
            raise

    async def dispatch(self):
        failures = 0
        for operation in await self.store.due():
            if operation["state"] == "queued" and not self.can_dispatch():
                await self.store.transition(operation["id"], "queued", "queued",
                                            "quiet_hours_deferred")
                continue
            try:
                await self.dispatch_one(operation)
            except Exception:
                failures += 1
                # Rotate failed pre-write reads without pretending delivery.
                await self.store.transition(operation["id"], "queued", "queued",
                                            "remote_read_unavailable")
        return failures

    async def run(self):
        if not await self.store.lease(self.token):
            return {"state": "busy"}
        try:
            await self.bind()
            await self.store.recover()
            failures = await self.dispatch() if self.writeback else 0
            pending = []
            for kind in ("pipelines", "users", "leads", "contacts", "tasks",
                         "companies", "notes"):
                if not await self.pull(kind):
                    pending.append(kind)
            # Incremental pages cannot establish whether unseen records were deleted.
            scans = await self.store.metadata("deleted_" + kind for kind in TOMBSTONE_KINDS)
            untrusted = [kind for kind in TOMBSTONE_KINDS
                         if scans.get("deleted_" + kind, {}).get("skipped")]
            state = "ready" if not pending and not failures and not untrusted else "partial"
            result = {"state": state, "checked_at": int(self.clock()),
                      "outbox_errors": failures}
            if pending:
                result["pending_scans"] = pending
            if untrusted:
                result["untrusted_scans"] = untrusted
            await self.store.set_meta("sync", result)
            return result
        except Exception as exc:
            result = {"state": "unavailable", "error": type(exc).__name__,
                      "checked_at": int(self.clock())}
            await self.store.set_meta("sync", result)
            return result
        finally:
            await self.store.release(self.token)
