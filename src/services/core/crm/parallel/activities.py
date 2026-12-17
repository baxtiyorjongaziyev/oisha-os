"""One POST per journal entry, including when the result is ambiguous."""
import time

from .remote import safe_note


async def publish(remote, lead, patch):
    lead_id = lead["id"]
    if "note" in patch:
        kind = "notes"
        path = f"/api/v4/leads/{lead_id}/notes"
        body = {"note_type": "common", "params": {"text": patch["note"]}}
    else:
        kind, path = "tasks", "/api/v4/tasks"
        body = dict(patch["task"], entity_id=lead_id, entity_type="leads",
                    responsible_user_id=lead["responsible_user_id"])
    response = await remote.request("post", path, json=[body])
    entity_id = int(response["_embedded"][kind][0]["id"])
    actual = await remote.request("get", f"{path}/{entity_id}")
    if actual.get("id") != entity_id or actual.get("entity_id") != lead_id:
        raise ValueError("Activity identity mismatch")
    if kind == "notes":
        actual = safe_note(actual)
        if actual["note_type"] != "common" or actual["params"]["text"] != patch["note"]:
            raise ValueError("Note mismatch")
    elif any(actual.get(k) != v for k, v in body.items()):
        raise ValueError("Task mismatch")
    return kind, actual


async def dispatch_activity(sync, operation, lead, patch):
    key = operation["id"]
    if operation["state"] != "queued":
        await sync.store.transition(key, "uncertain", "conflict", "manual_review_required")
        return
    if not await sync.store.transition(key, "queued", "sending"):
        return
    try:
        kind, actual = await publish(sync.remote, lead, patch)
        await sync.store.upsert(kind, actual, int(time.time()))
    except Exception:
        await sync.store.state(key, "uncertain", "write_outcome_unknown")
        raise
    await sync.store.state(key, "applied", "verified_by_readback")
