"""CRM outcomes without an invented Meta lead ID. No raw identifiers in storage."""
from __future__ import annotations

import math
import re
import time

from . import capi_platform_store, meta_capi

LOW_QUALITY = 24466626


def identifiers(contact):
    result = {}
    for field in contact.get("custom_fields_values") or []:
        code = field.get("field_code")
        for item in field.get("values") or []:
            value = str(item.get("value") or "").strip()
            if code == "PHONE" and re.fullmatch(r"[+0-9() -]+", value):
                digits = re.sub(r"\D", "", value)
                if re.fullmatch(r"(998)?[1-9][0-9]{8}", digits):
                    result.setdefault("ph", [meta_capi.hash_phone(digits)])
            if code == "EMAIL" and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
                result.setdefault("em", [meta_capi.hash_email(value)])
    return result


def excluded(lead):
    return lead.get("status_id") == 143 and lead.get("loss_reason_id") == LOW_QUALITY


def purchase(lead, contact, *, consent, currency, attributed):
    if consent is not True or attributed is not False or lead.get("status_id") != 142:
        return None
    tags = (lead.get("_embedded") or {}).get("tags") or []
    if not any(str(tag.get("name")).strip().casefold() == "tez natija" for tag in tags):
        return None
    value, closed, deal = lead.get("price"), lead.get("closed_at"), lead.get("id")
    if type(deal) is not int or deal <= 0 or type(closed) is not int:
        return None
    if currency != "UZS" or type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        return None
    if not time.time() - 604800 <= closed <= time.time():
        return None
    user = identifiers(contact)
    if not user:
        return None
    return {"event_name": "Purchase", "event_id": f"amo-won-{deal}", "event_time": closed,
            "action_source": "other", "user_data": user,
            "custom_data": {"value": value, "currency": currency}}


async def queue_purchase(lead, contact, **permissions):
    event = purchase(lead, contact, **permissions)
    if not event or not meta_capi.is_enabled():
        return "skipped"
    cfg = meta_capi._config()
    mode = "test" if cfg["test_code"] else "live"
    created = await capi_platform_store.enqueue(event, "crm", cfg["dataset_id"], mode)
    return "queued" if created else "duplicate"
