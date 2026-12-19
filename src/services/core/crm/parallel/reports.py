"""Use one fresh Oisha snapshot for the whole period, never mix sources."""
import json
import logging
import time

from . import runtime


def freshness_keys(kinds):
    return [prefix + kind for kind in kinds for prefix in ("checked_", "cursor_", "deleted_", "progress_")]


async def mirror_fresh(store, kinds):
    meta = await store.metadata(["sync", *freshness_keys(kinds)])
    return coverage_fresh(meta, kinds)


def coverage_fresh(meta, kinds):
    now = time.time()
    sync = meta.get("sync", {})
    if sync.get("state") != "ready":
        return False
    for kind in kinds:
        # A resumed scan can finish now but only cover changes through its start.
        cursor = meta.get("cursor_" + kind, 0)
        checked = meta.get("checked_" + kind, 0)
        if not now - 1800 <= cursor <= checked <= now:
            return False
        if (meta.get("deleted_" + kind, {})).get("skipped"):
            return False
        if meta.get("progress_" + kind):
            return False
    return True


async def period_snapshot(start, end):
    if not runtime.enabled():
        return None
    try:
        store = await runtime.get_store()
        kinds = ("leads", "contacts", "companies", "notes", "tasks", "users")
        if not await mirror_fresh(store, kinds):
            return None
        rows = await store.sql(
            """SELECT kind,payload FROM parallel_crm_entities AS e
            WHERE COALESCE(json_extract(payload,'$.is_deleted'),0)=0 AND
            (e.kind!='notes' OR NOT EXISTS (
                SELECT 1 FROM parallel_crm_entities AS parent
                WHERE parent.kind='leads' AND parent.id=json_extract(e.payload,'$.entity_id')
                  AND json_extract(parent.payload,'$.is_deleted')=1
            )) AND
            (kind IN ('leads','tasks','users') OR
             (kind IN ('contacts','companies','notes') AND
              json_extract(payload,'$.created_at') BETWEEN ? AND ?))""", [start, end])
        return partition(rows, start, end)
    except Exception as exc:
        logging.getLogger(__name__).warning("CRM snapshot unavailable: %s", type(exc).__name__)
        return None


def partition(rows, start, end):
    data = {k: [] for k in ("leads", "contacts", "companies", "notes", "tasks", "users")}
    for row in rows:
        data[row["kind"]].append(json.loads(row["payload"]))

    def within(kind, field="created_at"):
        return [x for x in data[kind] if start <= (x.get(field) or 0) <= end]

    return (
        data["leads"], within("leads"), within("leads", "closed_at"),
        within("contacts"), within("companies"),
        [x for x in within("notes") if x.get("note_type") in ("call_in", "call_out")],
        [x for x in data["tasks"] if x.get("is_completed") is False],
        within("tasks"), [x for x in within("tasks", "updated_at") if x.get("is_completed")],
        {x["id"]: x["name"] for x in data["users"]},
    )
