"""Resume eligible Hunter events through the same intake checks as fresh deliveries."""
import json
import time

from .hunter import Candidate, FAILED, MAX_ATTEMPTS, _RETRY_AFTER_SECONDS
from .meta_replay import claim_retry, pending_rows, submit_checked


async def retry_rows(writer, limit, stats):
    rows = await pending_rows(writer, int(time.time()) - _RETRY_AFTER_SECONDS, limit)
    for row in rows:
        attempts = int(row["attempts"])
        exhausted = attempts >= MAX_ATTEMPTS
        if not await claim_retry(writer, row["id"], FAILED if exhausted else "retried"):
            continue
        if exhausted:
            stats["failed"] += 1
            continue
        result = await submit_checked(writer, Candidate(
            source=row["source"], kind=row["kind"], name=row["name"],
            phone=row["phone"], external_id=row["external_id"], note=row["note"] or "",
            custom_fields=json.loads(row["custom_fields"]) if row["custom_fields"] else None,
        ), attempts=attempts + 1)
        stats["retried"] += 1
        if result.ok:
            stats["sent"] += 1
    return stats
