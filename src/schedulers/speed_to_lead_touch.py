"""Speed-to-lead: "lidga javob berildi" ni faqat haqiqiy aloqa boʻyicha aniqlash.

Egasi qoidasi (2026-12-11): javob = ulangan qoʻngʻiroq (davomiyligi > 0) yoki mijozga
odam yuborgan xabar. Bosqich oʻzgarishi, teg, izoh yoki ulanmagan qoʻngʻiroq javob emas.
Qoʻngʻiroq yozuvi telefoniyaga qarab lidga yoki kontaktga tushadi — ikkalasi ham koʻriladi.

Masʼul: avval lidning "Sotuvchi" maydoni, keyin sotuvchi tegi, keyin masʼul user
(umumiy "Sotuv boʻlimi" akkauntidan tashqari). Ism va Telegram — asosiy jamoa roʻyxatidan.
"""
from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List, Optional

CHAT_EVENT = "outgoing_chat_message"
CALL_NOTE_TYPES = ("call_out", "call_in")


def human_chat_ts(events: Iterable[Dict[str, Any]], created: int) -> Optional[int]:
    times = [int(e["created_at"]) for e in events
             if e.get("type") == CHAT_EVENT and int(e.get("created_by") or 0) != 0
             and int(e.get("created_at") or 0) >= created]
    return min(times) if times else None


def connected_call_ts(notes: Iterable[Dict[str, Any]], created: int) -> Optional[int]:
    times = []
    for n in notes:
        params = n.get("params") or {}
        try:
            duration = int(params.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        if n.get("note_type") in CALL_NOTE_TYPES and duration > 0 and int(n.get("created_at") or 0) >= created:
            times.append(int(n["created_at"]))
    return min(times) if times else None


def format_duration(minutes: float) -> str:
    """205 -> "3 soat 25 daqiqa", 1505 -> "1 kun 1 soat 5 daqiqa"; nol birliklar tushib qoladi."""
    total = int(minutes)
    if total < 1:
        return "1 daqiqadan kam"
    days, rest = divmod(total, 1440)
    hours, mins = divmod(rest, 60)
    parts = [f"{v} {u}" for v, u in ((days, "kun"), (hours, "soat"), (mins, "daqiqa")) if v]
    return " ".join(parts)


def clean_title(name: Any, lead_id: Any) -> str:
    """Lid nomidagi ortiqcha ajratuvchilarni ("Одил |") tozalab, HTML escape qiladi."""
    text = str(name or "").strip().strip("|-–—,;:/ ").strip()
    return html.escape(text or f"Lid #{lead_id}")


def _seller_field_value(lead: Dict[str, Any]) -> str:
    try:
        from src.services.core.crm.seller_field import SELLER_FIELD_ID
    except ImportError:  # API qatlami yoʻq muhit — teg boʻyicha aniqlanadi
        return ""
    for field in lead.get("custom_fields_values") or []:
        if field.get("field_id") == SELLER_FIELD_ID:
            for value in field.get("values") or []:
                if value.get("value"):
                    return str(value["value"])
    return ""


def lead_seller(lead: Dict[str, Any]) -> Optional[Any]:
    """Lidning sotuvchisi (team_roster StaffMember) yoki None."""
    from src.services.core.crm.team_roster import find_staff, get_lead_assigned_seller

    field_value = _seller_field_value(lead)
    by_field = find_staff(field_value) if field_value else None
    if by_field:
        return by_field
    return get_lead_assigned_seller(lead)


def staff_mention(staff: Any) -> str:
    from src.services.core.crm.staff_address import address_name_of

    name = html.escape(address_name_of(staff, staff.slug))
    return f'<a href="tg://user?id={int(staff.tg_user_id)}">{name}</a>' if staff.tg_user_id else f"<b>{name}</b>"


async def fetch_call_notes(amocrm: Any, lead: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Lid va uning kontaktlaridagi (3 tagacha) qoʻngʻiroq yozuvlari."""
    targets = [("leads", int(lead["id"]))]
    for contact in ((lead.get("_embedded") or {}).get("contacts") or [])[:3]:
        if contact.get("id"):
            targets.append(("contacts", int(contact["id"])))
    notes: List[Dict[str, Any]] = []
    for entity_type, entity_id in targets:
        notes += await amocrm.get_notes(
            entity_type, entity_id=entity_id, note_types=list(CALL_NOTE_TYPES), limit=100
        ) or []
    return notes


async def real_touch_ts(amocrm: Any, lead: Dict[str, Any], created: int) -> Optional[int]:
    from src.services.core.marketing.attribution_sync import _fetch_lead_events

    chat = human_chat_ts(await _fetch_lead_events(amocrm, int(lead["id"])), created)
    call = connected_call_ts(await fetch_call_notes(amocrm, lead), created)
    times = [t for t in (chat, call) if t]
    return min(times) if times else None
