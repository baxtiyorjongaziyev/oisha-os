"""Bind resolved phone numbers into amoCRM deal Contact PHONE fields."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.services.core.crm.phone_hunter.context_extractor import (
    OWNER_DEAL_CONTACT,
    OWNER_IGNORE,
    OWNER_OTHER_CARD,
    OWNER_SELF,
    ChatTurn,
    PhoneOwnership,
    classify_phones_in_context,
    extract_shared_contact,
    format_e164_uz,
    has_potential_phone_signal,
)
from src.services.core.crm.tg_amo_bridge.analyzer import CLOSED_STATUS_IDS, contact_phones

logger = logging.getLogger("OishaPhoneBinder")


@dataclass(frozen=True)
class BindResult:
    ok: bool
    action: str  # "added_to_contact" | "created_and_linked" | "linked_existing" | "already_present" | "skipped"
    lead_id: Optional[int] = None
    contact_id: Optional[int] = None
    phone: str = ""
    reason: str = ""


def _tail9(phone: str) -> str:
    digits = re.sub(r"\D+", "", str(phone or ""))
    return digits[-9:] if len(digits) >= 9 else ""


def _lead_primary_cid(lead: Optional[Dict[str, Any]]) -> Optional[int]:
    if not isinstance(lead, dict):
        return None
    contacts = (lead.get("_embedded") or {}).get("contacts") or lead.get("contacts") or []
    for item in contacts:
        cid = int(item.get("id") or 0) if isinstance(item, dict) else 0
        if cid > 0:
            return cid
    return None


def _lead_matches_tg(lead: Dict[str, Any], sender_id: Optional[int], username: Optional[str]) -> bool:
    uname = (username or "").lstrip("@").strip().lower()
    tags = [str(t.get("name") or "").lower() for t in ((lead.get("_embedded") or {}).get("tags") or []) if isinstance(t, dict)]
    if uname and f"tg:@{uname}" in tags:
        return True
    name_low = str(lead.get("name") or "").lower()
    if uname and f"@{uname}" in name_low:
        return True
    if sender_id and str(sender_id) in name_low:
        return True
    return False


async def _fetch_lead_with_contacts(crm: Any, lead_id: int) -> Optional[Dict[str, Any]]:
    if hasattr(crm, "_authed_request") and hasattr(crm, "base_url"):
        import requests

        resp = await crm._authed_request(
            requests.get,
            f"{crm.base_url}/api/v4/leads/{int(lead_id)}",
            params={"with": "contacts"},
            timeout=25,
        )
        if resp is not None and resp.status_code == 200:
            return resp.json()
    if hasattr(crm, "get_lead"):
        return await crm.get_lead(int(lead_id))
    return None


async def _lookup_hunter_lead(db_pool: Any, sender_id: Optional[int], username: Optional[str]) -> Optional[int]:
    if db_pool is None:
        return None
    keys: List[str] = []
    if sender_id:
        keys.append(f"ext:tg:{int(sender_id)}")
    uname = (username or "").lstrip("@").strip().lower()
    if uname and len(uname) >= 4:
        keys.append(f"user:{uname}")
    for key in keys:
        try:
            rows = await db_pool.execute(
                "SELECT lead_id FROM hunter_keys WHERE key=? AND lead_id IS NOT NULL",
                [key],
            )
            if rows and rows[0].get("lead_id"):
                return int(rows[0]["lead_id"])
        except Exception as exc:
            logger.debug("[PHONE-BIND] hunter_keys lookup skipped: %s", type(exc).__name__)
    return None


async def find_sender_open_deal(
    crm: Any,
    *,
    sender_id: Optional[int],
    username: Optional[str] = None,
    sender_name: str = "",
    db_pool: Any = None,
    bridge_store: Any = None,
) -> Tuple[Optional[int], Optional[int], Optional[Dict[str, Any]]]:
    """Locate the open amoCRM deal and primary contact for a Telegram interlocutor."""
    candidate_ids: List[int] = []
    hunter_lid = await _lookup_hunter_lead(db_pool, sender_id, username)
    if hunter_lid:
        candidate_ids.append(hunter_lid)

    if bridge_store and sender_id and hasattr(bridge_store, "get_chat_link"):
        cached = await bridge_store.get_chat_link(int(sender_id))
        if cached and cached.get("linked_lead_id"):
            lid = int(cached["linked_lead_id"])
            if lid not in candidate_ids:
                candidate_ids.append(lid)

    for lid in candidate_ids:
        lead = await _fetch_lead_with_contacts(crm, lid)
        if lead and int(lead.get("status_id") or 0) not in CLOSED_STATUS_IDS:
            return lid, _lead_primary_cid(lead), lead

    uname = (username or "").lstrip("@").strip()
    if uname and hasattr(crm, "search_leads"):
        for query in (f"tg:@{uname}", uname):
            for item in await crm.search_leads(query, limit=5) or []:
                if int(item.get("status_id") or 0) in CLOSED_STATUS_IDS:
                    continue
                if _lead_matches_tg(item, sender_id, uname):
                    lid = int(item["id"])
                    return lid, _lead_primary_cid(item), item

    if sender_name and hasattr(crm, "search_leads"):
        dm_title = f"DM Lead: {sender_name.strip()}"
        matches = [
            it for it in (await crm.search_leads(dm_title, limit=5) or [])
            if int(it.get("status_id") or 0) not in CLOSED_STATUS_IDS
            and str(it.get("name") or "").strip().lower() == dm_title.lower()
        ]
        if len(matches) == 1:
            lid = int(matches[0]["id"])
            return lid, _lead_primary_cid(matches[0]), matches[0]

    return None, None, None


async def find_target_card_by_hint(
    crm: Any, *, target_hint: str, person_name: str
) -> Tuple[Optional[int], Optional[int], Optional[Dict[str, Any]]]:
    """Search amoCRM for a unique open card matching an explicit third-party target hint."""
    if not hasattr(crm, "search_leads"):
        return None, None, None
    for query in [q.strip() for q in (target_hint, person_name) if q and len(q.strip()) >= 3]:
        hits = [
            it for it in (await crm.search_leads(query, limit=5) or [])
            if int(it.get("status_id") or 0) not in CLOSED_STATUS_IDS
            and query.lower() in str(it.get("name") or "").lower()
        ]
        if len(hits) == 1:
            lead = hits[0]
            return int(lead["id"]), _lead_primary_cid(lead), lead
    return None, None, None


async def _ensure_contact_and_link(
    crm: Any, *, lead_id: int, display_name: str, formatted: str
) -> Tuple[Optional[int], str]:
    """Find or create a contact with `formatted` phone and link it to `lead_id`."""
    existing = await crm.find_contacts_by_phone_async(formatted) if hasattr(crm, "find_contacts_by_phone_async") else []
    if existing:
        cid = int(existing[0]["id"])
        action = "linked_existing"
    else:
        cid = await asyncio.to_thread(crm.create_contact, display_name, formatted)
        action = "created_and_linked"
    if not cid:
        return None, "contact_create_failed"
    linked = await crm.link_contact_to_lead_async(lead_id, int(cid))
    if not linked:
        return int(cid), "link_failed"
    return int(cid), action


async def _persist_self_links(
    *,
    lead_id: int,
    contact_id: int,
    formatted: str,
    sender_id: Optional[int],
    username: Optional[str],
    db: Any,
    db_pool: Any,
    bridge_store: Any,
) -> None:
    if db_pool is not None:
        try:
            now = int(time.time())
            await db_pool.execute(
                """INSERT INTO hunter_keys(key, lead_id, reserved_at, updated_at)
                VALUES (?, ?, NULL, ?)
                ON CONFLICT(key) DO UPDATE SET lead_id=excluded.lead_id, updated_at=excluded.updated_at""",
                [f"phone:{formatted}", int(lead_id), now],
            )
            await db_pool.commit()
        except Exception as exc:
            logger.debug("[PHONE-BIND] hunter_keys update skipped: %s", type(exc).__name__)
    if db is not None and sender_id and hasattr(db, "upsert_user"):
        try:
            await db.upsert_user(int(sender_id), phone=formatted)
        except Exception as exc:
            logger.debug("[PHONE-BIND] db.upsert_user skipped: %s", type(exc).__name__)
    if bridge_store is not None and sender_id and hasattr(bridge_store, "upsert_chat_link"):
        try:
            await bridge_store.upsert_chat_link(
                int(sender_id),
                phone=formatted.lstrip("+"),
                username=username,
                linked_contact_id=int(contact_id),
                linked_lead_id=int(lead_id),
            )
        except Exception as exc:
            logger.debug("[PHONE-BIND] bridge_store update skipped: %s", type(exc).__name__)


async def _write_bind_note_and_title(
    crm: Any,
    *,
    lead_id: int,
    lead_title: str,
    formatted: str,
    owner_kind: str,
    clean_name: str,
    display_name: str,
    source: str,
) -> None:
    if owner_kind == OWNER_SELF and lead_title.startswith("DM Lead:") and formatted not in lead_title and hasattr(crm, "patch_lead"):
        await crm.patch_lead(int(lead_id), {"name": f"{lead_title} ({formatted})"})
    owner_desc = display_name if owner_kind != OWNER_SELF else f"{clean_name} (mijozning oʻzi)"
    note = (
        f"📞 [Oisha Auto-Phone] Telefon raqami kontakt kartochkasiga avtomatik kiritildi: {formatted}\n"
        f"• Kimniki: {owner_desc}\n"
        f"• Manba: {source}"
    )
    if hasattr(crm, "add_lead_note"):
        note_fn = crm.add_lead_note
        await (note_fn(int(lead_id), note) if asyncio.iscoroutinefunction(note_fn) else asyncio.to_thread(note_fn, int(lead_id), note))


async def bind_phone_to_lead(
    crm: Any,
    *,
    lead_id: int,
    phone: str,
    person_name: str,
    owner_kind: str = OWNER_SELF,
    role_note: str = "",
    source: str = "chat_context",
    sender_id: Optional[int] = None,
    username: Optional[str] = None,
    db: Any = None,
    db_pool: Any = None,
    bridge_store: Any = None,
) -> BindResult:
    """Attach `phone` into the Contact PHONE section of `lead_id` in amoCRM."""
    formatted = format_e164_uz(phone)
    if not formatted or crm is None or int(lead_id or 0) <= 0:
        return BindResult(False, "skipped", lead_id=lead_id, reason="invalid_phone_or_lead")

    lead = await _fetch_lead_with_contacts(crm, int(lead_id))
    if not lead:
        return BindResult(False, "skipped", lead_id=lead_id, reason="lead_not_found")

    primary_cid = _lead_primary_cid(lead)
    clean_name = (person_name or "").strip() or "Mijoz"
    display_name = f"{clean_name} ({role_note})" if (owner_kind != OWNER_SELF and role_note) else clean_name

    if owner_kind == OWNER_SELF and primary_cid:
        details = await crm.get_contact_details_async(primary_cid) if hasattr(crm, "get_contact_details_async") else None
        if details and any(_tail9(p) == _tail9(formatted) for p in contact_phones(details)):
            await _persist_self_links(
                lead_id=lead_id, contact_id=primary_cid, formatted=formatted,
                sender_id=sender_id, username=username, db=db, db_pool=db_pool, bridge_store=bridge_store,
            )
            return BindResult(True, "already_present", lead_id=lead_id, contact_id=primary_cid, phone=formatted)
        if not await crm.add_phone_to_contact_async(primary_cid, formatted):
            return BindResult(False, "skipped", lead_id=lead_id, contact_id=primary_cid, reason="add_phone_failed")
        getattr(crm, "_contact_details_cache", {}).pop(primary_cid, None)
        cid, action = primary_cid, "added_to_contact"
    else:
        cid, action = await _ensure_contact_and_link(crm, lead_id=int(lead_id), display_name=display_name, formatted=formatted)
        if not cid or action.endswith("_failed"):
            return BindResult(False, "skipped", lead_id=lead_id, contact_id=cid, reason=action)

    if owner_kind == OWNER_SELF:
        await _persist_self_links(
            lead_id=int(lead_id), contact_id=int(cid), formatted=formatted,
            sender_id=sender_id, username=username, db=db, db_pool=db_pool, bridge_store=bridge_store,
        )
    await _write_bind_note_and_title(
        crm, lead_id=int(lead_id), lead_title=str(lead.get("name") or "").strip(),
        formatted=formatted, owner_kind=owner_kind, clean_name=clean_name, display_name=display_name, source=source,
    )
    logger.info("[PHONE-BIND] %s lead=%s contact=%s phone=%s kind=%s", action, lead_id, cid, f"***{formatted[-2:]}", owner_kind)
    return BindResult(True, action, lead_id=int(lead_id), contact_id=int(cid), phone=formatted)


async def apply_ownership_to_amocrm(
    crm: Any,
    ownership: PhoneOwnership,
    *,
    sender_id: Optional[int],
    username: Optional[str],
    sender_name: str,
    db: Any = None,
    db_pool: Any = None,
    bridge_store: Any = None,
) -> BindResult:
    """Route a classified `PhoneOwnership` to the right amoCRM card."""
    if ownership.owner_kind == OWNER_IGNORE:
        return BindResult(False, "skipped", reason="ignored_by_context")

    if ownership.owner_kind == OWNER_OTHER_CARD:
        target_lid, _, _ = await find_target_card_by_hint(
            crm, target_hint=ownership.target_hint, person_name=ownership.person_name
        )
        if target_lid:
            return await bind_phone_to_lead(
                crm,
                lead_id=target_lid,
                phone=ownership.phone,
                person_name=ownership.person_name,
                owner_kind=OWNER_SELF,
                role_note=ownership.role_note,
                source=f"{ownership.source} (yuboruvchi: {sender_name})",
            )

    lead_id, _, _ = await find_sender_open_deal(
        crm, sender_id=sender_id, username=username, sender_name=sender_name,
        db_pool=db_pool, bridge_store=bridge_store,
    )
    if not lead_id:
        return BindResult(False, "skipped", reason="no_open_deal_found")

    eff_kind = OWNER_DEAL_CONTACT if ownership.owner_kind == OWNER_OTHER_CARD else ownership.owner_kind
    return await bind_phone_to_lead(
        crm,
        lead_id=lead_id,
        phone=ownership.phone,
        person_name=ownership.person_name,
        owner_kind=eff_kind,
        role_note=ownership.role_note or ("boshqa sdelka kontakti" if ownership.owner_kind == OWNER_OTHER_CARD else ""),
        source=ownership.source,
        sender_id=sender_id if eff_kind == OWNER_SELF else None,
        username=username if eff_kind == OWNER_SELF else None,
        db=db,
        db_pool=db_pool,
        bridge_store=bridge_store,
    )


from src.services.core.crm.phone_hunter.turn_loader import collect_recent_dm_turns  # noqa: E402,F401
