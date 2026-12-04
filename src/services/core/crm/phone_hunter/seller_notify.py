"""Seller assignment resolution and missing-phone Telegram/amoCRM notifications."""
from __future__ import annotations

import html
import logging
import time
from typing import Any, Dict, Optional, Tuple

from src.services.core.crm.lead_owner_resolver import _tag_names, canonical_name, owners_from_tags
from src.services.core.crm.phone_hunter.alert_store import (
    get_alert_row,
    mark_task_created,
    record_seller_prompt,
    should_remind_seller,
)
from src.services.core.crm.seller_field import SELLER_FIELD_ID
from src.time_utils import is_quiet_hours

logger = logging.getLogger("OishaPhoneSellerNotify")

# Live amoCRM enum IDs for field 1559389 ("Sotuvchi") verified 2026-12-03.
_SELLER_ENUM_TO_KEY: Dict[int, str] = {
    1390507: "rayxona",
    1390509: "shahnoza",
    1390511: "mumtozmaxal",
}
_SELLER_KEY_ALIASES: Dict[str, str] = {
    "rayxon": "rayxona",
    "rayxona": "rayxona",
    "rayhona": "rayxona",
    "mumtoz": "mumtozmaxal",
    "mumtozmaxal": "mumtozmaxal",
    "shahnoza": "shahnoza",
    "shaxnoza": "shahnoza",
}


async def resolve_deal_seller(lead: Dict[str, Any], db_pool: Any = None) -> Optional[str]:
    """Return canonical seller key (`rayxona`|`mumtozmaxal`|`shahnoza`) if assigned."""
    for field_item in lead.get("custom_fields_values") or []:
        if not isinstance(field_item, dict):
            continue
        fid = int(field_item.get("field_id") or 0)
        fname = str(field_item.get("field_name") or "").strip().lower()
        if fid != SELLER_FIELD_ID and fname not in {"sotuvchi", "menejer", "seller"}:
            continue
        for val in field_item.get("values") or []:
            if not isinstance(val, dict):
                continue
            enum_id = int(val.get("enum_id") or 0)
            if enum_id in _SELLER_ENUM_TO_KEY:
                return _SELLER_ENUM_TO_KEY[enum_id]
            mapped = _SELLER_KEY_ALIASES.get(canonical_name(str(val.get("value") or "")).lower())
            if mapped:
                return mapped

    for owner in owners_from_tags(_tag_names(lead)):
        mapped = _SELLER_KEY_ALIASES.get(owner.lower())
        if mapped:
            return mapped

    if db_pool is not None and lead.get("id"):
        try:
            rows = await db_pool.execute(
                "SELECT employee_name FROM lead_assignments WHERE lead_id=? AND state IN ('assigned','working')",
                [int(lead["id"])],
            )
            if rows and rows[0].get("employee_name"):
                return _SELLER_KEY_ALIASES.get(canonical_name(str(rows[0]["employee_name"])).lower())
        except Exception:
            pass
    return None


def _resolve_seller_destination(seller_key: str) -> Tuple[int, Optional[int], str, str]:
    """Return `(sales_group_id, topic_id, display_name, @handle)` for `seller_key`."""
    from src.schedulers.remote_staff_checkin_scheduler import SALES_GROUP_ID, get_reps
    from src.services.core.crm.team_roster import find_staff

    staff = find_staff(seller_key)
    display_name = staff.name.split()[0] if staff else seller_key.capitalize()
    handle = staff.tg_username if (staff and staff.tg_username) else ""
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"

    rep_lookup = "rayxon" if seller_key == "rayxona" else seller_key
    topic_id: Optional[int] = None
    for rep in get_reps():
        r_key = str(rep.get("key") or "").strip().lower()
        if r_key in {rep_lookup, seller_key}:
            raw_topic = rep.get("topic")
            topic_id = int(raw_topic) if raw_topic else None
            if not handle and rep.get("tg"):
                handle = str(rep["tg"])
            break
    return SALES_GROUP_ID, topic_id, display_name, handle


async def notify_assigned_seller(
    *,
    bot_runtime: Any,
    crm: Any,
    db_pool: Any,
    lead: Dict[str, Any],
    seller_key: str,
    tg_username: str,
) -> bool:
    """Alert the assigned seller in her Sales topic to clarify and reply with the client's phone."""
    if bot_runtime is None or is_quiet_hours():
        return False
    lid = int(lead["id"])
    if not await should_remind_seller(db_pool, lid, seller_key=seller_key):
        return False

    existing_row = await get_alert_row(db_pool, lid)
    task_created = bool(existing_row and existing_row.get("task_created"))
    group_id, topic_id, seller_name, handle = _resolve_seller_destination(seller_key)
    subdomain = getattr(crm, "subdomain", "") or "jonbranding"
    lead_url = f"https://{subdomain}.amocrm.ru/leads/detail/{lid}"
    mention = f"{html.escape(seller_name)} ({html.escape(handle)})" if handle else html.escape(seller_name)
    tg_line = f"• <b>Telegram:</b> @{html.escape(tg_username.lstrip('@'))}\n" if tg_username else ""
    msg_html = (
        f"📞 <b>Telefon raqami yoʻq sdelka</b> — {mention}\n\n"
        f"• <b>Bitim:</b> <a href=\"{html.escape(lead_url)}\">{html.escape(str(lead.get('name') or f'#{lid}'))}</a> "
        f"(<code>#{lid}</code>)\n"
        f"{tg_line}\n"
        "👉 Mijozdan telefon raqamini aniqlashtirib, <b>shu xabarga reply qilib</b> raqamni "
        "(<code>+998...</code>) yozib yuboring — Oisha uni avtomatik amoCRM kontaktiga kiritib qoʻyadi."
    )
    sent = await bot_runtime.send_message(
        group_id, msg_html, parse_mode="html", message_thread_id=topic_id
    )
    msg_id = getattr(sent, "message_id", None) or getattr(sent, "id", None)
    await record_seller_prompt(
        db_pool,
        lead_id=lid,
        lead_name=str(lead.get("name") or ""),
        seller_key=seller_key,
        tg_chat_id=group_id,
        tg_topic_id=topic_id,
        prompt_msg_id=int(msg_id) if msg_id else None,
        tg_username=tg_username,
        task_created=task_created,
    )
    # The prompt is stored first, so a quick reply finds its deal and a task error cannot repeat it.
    if not task_created and hasattr(crm, "create_task"):
        due_ts = int(time.time()) + 4 * 3600
        t_text = f"📞 [{seller_name}] Mijozning telefon raqamini aniqlashtirib kontaktga kiriting (bitim #{lid})"
        try:
            if await crm.create_task(element_id=lid, text=t_text, complete_till=due_ts):
                await mark_task_created(db_pool, lid)
        except Exception as exc:
            logger.warning("[PHONE-HUNTER] vazifa ochilmadi lead=%s: %s", lid, type(exc).__name__)
    return True
