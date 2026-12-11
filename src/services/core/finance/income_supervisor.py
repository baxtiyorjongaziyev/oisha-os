"""
Income seller attribution supervisor (Oisha AI Nazoratchi).

Monitors Airtable 'Tranzaksiyalar' table for incoming revenue records,
identifies which sales manager closed each deal (via linked projects,
AmoCRM deal lookup, phone/client matching, or note text), updates Airtable
records with the identified seller, and alerts the team via Telegram.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import requests

from src.services.core.finance import team_directory
from src.settings import settings

logger = logging.getLogger("OishaIncomeSupervisor")

# AmoCRM responsible_user_id -> Airtable 'Jamoa' record ID.
# 13021974 = "Sotuv boʻlimi" umumiy akkaunti: unda hamma sotuvchi ishlaydi, u bitta odam emas.
# Shuning uchun u yerda yoʻq — tegsiz lid sotuvchisi taxmin qilinmaydi, egasidan soʻraladi.
AMOCRM_USER_TO_JAMOA: Dict[int, str] = {
    8128012: "reccXjZIGIcRezKgB",   # Baxtiyorjon Gaziyev
    13838466: "recfj3ExodGmnN2VW",  # Oydin Ermuhammadova
    13841510: "recfj3ExodGmnN2VW",  # Oydin Ermuhammadova
}

# Sotuvchi ismi va Telegrami kodda saqlanmaydi — Airtable "Jamoa" jadvalidan
# (team_directory). Quyidagi taxalluslar faqat Izoh matnidagi qisqa ismlar uchun.
NAME_TO_JAMOA: Dict[str, str] = {
    "shahnoza": "rec8fmSHRpZi5Rx9N",
    "shaxnoza": "rec8fmSHRpZi5Rx9N",
    "baxtiyorjon": "reccXjZIGIcRezKgB",
    "baxtiyor": "reccXjZIGIcRezKgB",
    "ahrorbek": "recp8ClrBsXi6G0Km",
    "ahror": "recp8ClrBsXi6G0Km",
    "oydin": "recfj3ExodGmnN2VW",
    "hasanboy": "recPi9SROzJNK8SX7",
}

# Strict boundary: All finance tracking and seller attribution starts from September 2026
SEPTEMBER_START_DATE: str = "2026-09-01"

# Unassigned-alert dedup. Persisted to disk so service restarts (deploys,
# watchdog) don't re-alert every unresolved Kirim record.
_ALERTED_STATE_PATH = Path(
    os.getenv("INCOME_SUPERVISOR_STATE_PATH", "data/income_supervisor_alerted.json")
)
_ALERTED_RECORD_IDS: Set[str] = set()
_ALERTED_LOADED = False


def _load_alerted_ids() -> Set[str]:
    global _ALERTED_LOADED
    if not _ALERTED_LOADED:
        _ALERTED_LOADED = True
        try:
            data = json.loads(_ALERTED_STATE_PATH.read_text(encoding="utf-8"))
            _ALERTED_RECORD_IDS.update(str(x) for x in data if x)
        except FileNotFoundError:
            pass
        except Exception as exc:
            logger.warning("[SUPERVISOR] Failed to load alert state: %s", exc)
    return _ALERTED_RECORD_IDS


def _save_alerted_ids() -> None:
    try:
        _ALERTED_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _ALERTED_STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(_ALERTED_RECORD_IDS)), encoding="utf-8")
        tmp.replace(_ALERTED_STATE_PATH)
    except Exception as exc:
        logger.warning("[SUPERVISOR] Failed to save alert state: %s", exc)


def _secret_text(value: Any) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value or "").strip()


def _send_tg_message(text: str, chat_id: int, topic_id: Optional[int] = None) -> bool:
    """Direct Telegram Bot API notification dispatch."""
    bot_token = _secret_text(getattr(settings, "BOT_TOKEN", None)) or os.getenv("BOT_TOKEN", "").strip()
    if not bot_token or not chat_id:
        return False

    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if topic_id is not None:
        payload["message_thread_id"] = topic_id

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        res = requests.post(url, json=payload, timeout=10)
        return res.status_code == 200
    except Exception as exc:
        logger.warning("[SUPERVISOR] Telegram dispatch failed: %s", exc)
        return False


def _dispatch_supervisor_alert(text: str) -> bool:
    """Send notification to Sales report topic (115) and Finance topic if configured."""
    sales_group_id = getattr(settings, "CRM_SALES_REPORT_GROUP_ID", None) or -1003854308552
    sales_topic_id = getattr(settings, "CRM_SALES_REPORT_TOPIC_ID", None) or 115
    return _send_tg_message(text, sales_group_id, sales_topic_id)


def extract_phone_numbers(text: str) -> List[str]:
    """Extract 9-12 digit phone numbers from text."""
    if not text:
        return []
    cleaned = re.sub(r"[\s\-\(\)]+", "", text)
    matches = re.findall(r"(?:998)?\d{9}", cleaned)
    results = []
    for m in matches:
        digits = m if len(m) == 9 else m[-9:]
        results.append(digits)
    return list(set(results))


def extract_brand_or_client(text: str) -> List[str]:
    """Extract brand name or client name markers from note text."""
    if not text:
        return []
    queries = []
    brand_match = re.search(r"Brand\s*(?:nomi)?\s*[:\-]\s*([^\n\r,]+)", text, re.IGNORECASE)
    if brand_match:
        queries.append(brand_match.group(1).strip())
    client_match = re.search(r"Mijoz\s*[:\-]\s*([^\n\r,]+)", text, re.IGNORECASE)
    if client_match:
        queries.append(client_match.group(1).strip())
    return queries


def _lead_resolution(lead: Dict[str, Any], team: Dict[str, Dict[str, str]], label: str) -> Optional[Dict[str, Any]]:
    """Lid teglaridagi sotuvchi ("menejer:Rayxona") masʼul userdan ustun — sotuvchilar bitta
    amoCRM akkauntida ishlaydi. Teg bor-u, aniq bitta sotuvchiga olib bormasa — taxmin qilinmaydi."""
    from src.services.core.crm.lead_owner_resolver import _tag_names, owners_from_tags

    owners = owners_from_tags(_tag_names(lead))
    if owners:
        seller_id = team_directory.find_seller(team, owners[0]) if len(owners) == 1 else None
        source = f"AmoCRM teg ({label})"
    else:
        seller_id = AMOCRM_USER_TO_JAMOA.get(lead.get("responsible_user_id"))
        source = f"AmoCRM {label}"
    if not seller_id:
        return None
    return {"seller_id": seller_id, "source": source, "lead_id": lead.get("id"), "lead_name": lead.get("name")}


def _fetch_project_record(record_id: str) -> Optional[Dict[str, Any]]:
    """Fetch one Loyihalar record by ID via the shared Airtable client."""
    from src.services.core.airtable_sync import AirtableSync

    proj_sync = AirtableSync(table_name="Loyihalar")
    response = proj_sync._request("GET", f"{proj_sync.endpoint}/{record_id}")
    if response is None or response.status_code != 200:
        return None
    return response.json()


async def resolve_seller_for_income(
    record: Dict[str, Any],
    airtable_sync: Any = None,
    amocrm_sync: Any = None,
    team: Optional[Dict[str, Dict[str, str]]] = None,
) -> Optional[Dict[str, Any]]:
    """Determine who sold this income entry."""
    team = team or {}
    fields = record.get("fields", {}) or {}
    trx_title = fields.get("Tranzaksiya", "")
    izoh = fields.get("Izoh", "")
    project_links = fields.get("Loyiha", []) or []

    # 1. Check linked Loyiha record
    if project_links and airtable_sync:
        project_id = project_links[0]
        try:
            proj = await asyncio.to_thread(_fetch_project_record, project_id)
            if proj:
                p_fields = proj.get("fields", {}) or {}
                p_seller = p_fields.get("Sotuvchi") or []
                if p_seller:
                    seller_id = p_seller[0] if isinstance(p_seller, list) else p_seller
                    return {
                        "seller_id": seller_id,
                        "source": "Loyiha kartasi",
                        "project_id": project_id,
                        "project_name": p_fields.get("Loyiha nomi") or trx_title,
                    }
        except Exception as exc:
            logger.debug("[SUPERVISOR] Failed to check project %s: %s", project_id, exc)

    # 2. Extract phone numbers and search AmoCRM
    phones = extract_phone_numbers(izoh)
    if amocrm_sync:
        for phone in phones:
            try:
                leads = await amocrm_sync.search_leads(phone, limit=2)
                for lead in leads:
                    found = _lead_resolution(lead, team, f"telefon ({phone})")
                    if found:
                        return found
            except Exception as exc:
                logger.debug("[SUPERVISOR] AmoCRM phone search failed: %s", exc)

    # 3. Extract brand/client or project query and search AmoCRM
    search_terms = extract_brand_or_client(izoh)
    if not search_terms and trx_title:
        clean_title = re.sub(r"^(?:Kirim\s*[\-\:]\s*|KIRIM\-[A-Za-z0-9\-]+\s*)", "", trx_title).strip()
        if len(clean_title) >= 3:
            search_terms.append(clean_title)

    if amocrm_sync:
        for term in search_terms:
            try:
                leads = await amocrm_sync.search_leads(term, limit=3)
                for lead in leads:
                    found = _lead_resolution(lead, team, f"bitim ({term})")
                    if found:
                        return found
            except Exception as exc:
                logger.debug("[SUPERVISOR] AmoCRM term search failed: %s", exc)

    # 4. Text keyword matching in Izoh
    lowered_izoh = izoh.lower()
    static = {k: v for k, v in NAME_TO_JAMOA.items() if not team or v in team}  # oʻchirilgan yozuv emas
    names = {**static, **team_directory.name_index(team)}
    for name_key, jamoa_id in names.items():
        if re.search(rf"\b{re.escape(name_key)}\b", lowered_izoh):
            return {
                "seller_id": jamoa_id,
                "source": f"Izohdagi ism ({name_key.title()})",
            }

    return None


def _select_name(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("name")
    return (value or "").strip()


def _is_unassigned_income(record: Dict[str, Any]) -> bool:
    """Post-September, non-cancelled Kirim with no seller yet."""
    fields = record.get("fields", {}) or {}
    sana = str(fields.get("Sana") or "").strip()
    if sana and sana < SEPTEMBER_START_DATE:
        return False
    if _select_name(fields.get("Holat")) == "Bekor qilingan":
        return False
    return _select_name(fields.get("Turi")) == "Kirim" and not fields.get("Sotuvchi")


def _resolved_message(fields: Dict[str, Any], resolution: Dict[str, Any],
                      team: Optional[Dict[str, Dict[str, str]]] = None) -> str:
    trx_title = fields.get("Tranzaksiya") or "Nomsiz kirim"
    summa = fields.get("Summa UZS") or fields.get("Summa") or 0
    valyuta = fields.get("Valyuta") or "UZS"
    izoh = (fields.get("Izoh") or "").strip()
    seller = team_directory.seller_label(team or {}, resolution["seller_id"])
    patent_extra = ""
    if "patent" in (trx_title + " " + izoh).lower() and summa > 5_000_000:
        patent_extra = " <i>(5 mln so'mi xizmat haqi hisoblanadi, qolgani davlat boji)</i>"
    return (
        "🟢 <b>[OISHA AI NAZORATCHI] Kirim sotuvchisi aniqlandi:</b>\n\n"
        f"💰 <b>Summa:</b> {summa:,.0f} {valyuta}{patent_extra}\n"
        f"📝 <b>Tranzaksiya:</b> {trx_title}\n"
        f"👤 <b>Sotuvchi:</b> {seller}\n"
        f"🔍 <b>Manba:</b> {resolution['source']}"
    )


def _unresolved_message(fields: Dict[str, Any]) -> str:
    trx_title = fields.get("Tranzaksiya") or "Nomsiz kirim"
    summa = fields.get("Summa UZS") or fields.get("Summa") or 0
    valyuta = fields.get("Valyuta") or "UZS"
    izoh = (fields.get("Izoh") or "").strip()
    snippet = (izoh[:150] + ("..." if len(izoh) > 150 else "")) if izoh else "Izoh yo'q"
    return (
        "⚠️ <b>[OISHA AI NAZORATCHI] Diqqat: Kirim bo'yicha sotuvchi aniqlanmadi!</b>\n\n"
        f"💰 <b>Summa:</b> {summa:,.0f} {valyuta}\n"
        f"📝 <b>Tranzaksiya:</b> {trx_title}\n"
        f"📋 <b>Izoh:</b> <i>{snippet}</i>\n\n"
        "❓ <i>Ushbu kirimni qaysi sotuvchi amalga oshirgan? Iltimos, Airtable'da 'Sotuvchi' ustuniga belgilang.</i>"
    )


async def _apply_resolution(at_sync: Any, record: Dict[str, Any], resolution: Dict[str, Any], notify: bool,
                            team: Optional[Dict[str, Dict[str, str]]] = None) -> bool:
    """Write seller to Airtable; announce only after a successful write."""
    rec_id = record.get("id")
    fields = record.get("fields", {}) or {}
    try:
        updated = await asyncio.to_thread(
            at_sync.update_project_fields, rec_id, {"Sotuvchi": [resolution["seller_id"]]}
        )
    except Exception as exc:
        logger.error("[SUPERVISOR] Failed to update Airtable for %s: %s", rec_id, exc)
        return False
    if not updated:
        # Record stays unassigned; announcing would repeat every cycle.
        logger.error("[SUPERVISOR] Airtable update failed for %s", rec_id)
        return False
    logger.info("[SUPERVISOR] Resolved seller for %s (%s)", rec_id, resolution["source"])
    if notify and not _dispatch_supervisor_alert(_resolved_message(fields, resolution, team)):
        logger.warning("[SUPERVISOR] Resolved alert for %s not delivered", rec_id)
    return True


def _alert_unresolved_once(record: Dict[str, Any], notify: bool) -> None:
    """Alert once per record; mark as alerted only after Telegram accepts it."""
    rec_id = record.get("id")
    alerted = _load_alerted_ids()
    if not notify or rec_id in alerted:
        return
    if _dispatch_supervisor_alert(_unresolved_message(record.get("fields", {}) or {})):
        alerted.add(rec_id)
        _save_alerted_ids()


_TEAM_ALERTED = False


async def _load_team(notify: bool) -> Dict[str, Dict[str, str]]:
    """Jamoa jadvali; oʻqib boʻlmasa — egaga bir marta ogohlantirish, ishlash davom etadi."""
    global _TEAM_ALERTED
    try:
        team = await team_directory.load_team()
        _TEAM_ALERTED = False
        return team
    except team_directory.TeamDirectoryError as exc:
        logger.error("[SUPERVISOR] Jamoa jadvali oʻqilmadi: %s", exc)
        if notify and not _TEAM_ALERTED:
            _TEAM_ALERTED = _dispatch_supervisor_alert(
                "⚠️ <b>[OISHA AI NAZORATCHI] Airtable dagi Jamoa jadvalini oʻqiy olmadim.</b>\n"
                "Sotuvchi ismlari koʻrsatilmaydi. Jadval yoki ustun nomi oʻzgarmaganini tekshiring.")
        return {}


async def supervise_recent_incomes(
    airtable_sync: Any = None,
    amocrm_sync: Any = None,
    notify_telegram: bool = True,
) -> Dict[str, int]:
    """Audit unassigned Kirim records, resolve sellers, and notify."""
    from src.services.core.airtable_sync import AirtableSync
    from src.services.core.crm.amocrm.sync import AmoCRMSync

    at_sync = airtable_sync or AirtableSync(table_name="Tranzaksiyalar")
    crm_sync = amocrm_sync or AmoCRMSync()
    try:
        raw_records = await asyncio.to_thread(at_sync.get_transactions, force_refresh=True)
    except Exception as exc:
        logger.error("[SUPERVISOR] Failed to query unassigned incomes: %s", exc)
        return {"checked": 0, "resolved": 0, "unresolved": 0}

    records = [r for r in raw_records if _is_unassigned_income(r)]
    stats = {"checked": len(records), "resolved": 0, "unresolved": 0}
    team = await _load_team(notify_telegram) if records else {}
    for record in records:
        resolution = await resolve_seller_for_income(record, airtable_sync=at_sync, amocrm_sync=crm_sync, team=team)
        if resolution and resolution.get("seller_id"):
            if await _apply_resolution(at_sync, record, resolution, notify_telegram, team):
                stats["resolved"] += 1
        else:
            stats["unresolved"] += 1
            _alert_unresolved_once(record, notify_telegram)
    return stats


async def income_supervisor_loop() -> None:
    """Continuous supervisor loop (runs every 120 seconds)."""
    logger.info("[SUPERVISOR] Oisha AI Income Supervisor started (interval: 120s).")
    await asyncio.sleep(45)  # initial boot cooldown
    while True:
        try:
            await supervise_recent_incomes(notify_telegram=True)
        except Exception as exc:
            logger.error("[SUPERVISOR] Error in income supervisor loop: %s", exc)
        await asyncio.sleep(120)
