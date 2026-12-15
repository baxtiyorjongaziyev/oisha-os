"""Lead custom fields from the mirrored amoCRM payload, shaped for reading.

amoCRM already sends each field's name with its values (``custom_fields_values``),
and the mirror keeps the whole payload, so no extra request is needed. This
module only reads that payload; it never writes to amoCRM or the mirror.
"""
from __future__ import annotations

from typing import Any

from src.services.core.crm.seller_field import SELLER_FIELD_ID

# Ad and analytics tracking fields: kept, but listed apart from the sales facts.
_TRACKING_PREFIXES = ("utm", "_ym", "roistat", "gclid", "fbclid", "yclid", "referrer",
                      "from", "openstat", "gclientid")
_TRACKING_NAMES = {"meta lead id", "meta form id", "meta ad id", "meta campaign id",
                   "meta adset id", "lead id"}


def _text(value: Any) -> str | None:
    if isinstance(value, bool):
        return "Ha" if value else "Yoʻq"
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip()):
        return str(value).strip()
    return None


def _values(field: dict) -> str | None:
    parts = []
    for item in field.get("values") or []:
        if isinstance(item, dict):
            text = _text(item.get("value"))
            if text:
                parts.append(text)
    return ", ".join(parts) or None


def _is_tracking(field: dict) -> bool:
    code = str(field.get("field_code") or "").lower()
    name = str(field.get("field_name") or "").strip().lower()
    return (code.startswith(_TRACKING_PREFIXES) or name.startswith(_TRACKING_PREFIXES)
            or name in _TRACKING_NAMES)


def lead_fields(lead: dict) -> dict[str, list[dict[str, Any]]]:
    """Filled custom fields: ``{"main": [...], "tracking": [...]}``, amoCRM order kept."""
    main: list[dict[str, Any]] = []
    tracking: list[dict[str, Any]] = []
    for field in lead.get("custom_fields_values") or []:
        if not isinstance(field, dict):
            continue
        name = _text(field.get("field_name"))
        value = _values(field)
        if not name or not value:
            continue
        row = {"id": field.get("field_id"), "name": name, "value": value}
        (tracking if _is_tracking(field) else main).append(row)
    return {"main": main, "tracking": tracking}


def seller_name(lead: dict) -> str | None:
    """The "Sotuvchi" field's value, or None when it is empty."""
    for field in lead.get("custom_fields_values") or []:
        if isinstance(field, dict) and field.get("field_id") == SELLER_FIELD_ID:
            return _values(field)
    return None
