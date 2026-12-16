"""RNP (Ruka Na Pulse) — kunlik sotuvchi reja/fakt hisoboti + Airtable panel sinxroni.

Kuniga bir marta (RNP_HOUR dan keyin):
  * sotuv guruhiga umumiy RNP jadvali (har sotuvchi: bugungi lid, suhbat, oy sotuvlari,
    tushum, reja %, temp boʻyicha oy oxiri prognozi);
  * har sotuvchiga oʻz topicida qisqa "rejaga yetib boryapsizmi" xabari;
  * Airtable "Sotuvchi natijalari" jadvaliga oy qatori (upsert) — bonus hisobi bilan.

Rejim: RNP_DAILY_MODE = off | shadow (default) | live.
  shadow — guruhga hech narsa yubormaydi, faqat egaga koʻrib chiqish uchun nusxa;
  Airtable sinxroni shadow va live da ishlaydi (bu maʼlumot, xabar emas).

Bonus qoidasi: Notion "Sotuv menejeri — Job Offer" (2026-12-04): oylik real tushumning
pogʻonali foizi — <40 mln 3%, 40 mln 4%, 50 mln 5%, 60 mln 6%, 80 mln 7%, 100 mln+ 8%.
FIX va qoʻngʻiroq KPI bonuslari bu yerda hisoblanmaydi.

Tushum manbasi (egasi qarori, 2026-12-10): Airtable moliya bazasidagi "Tranzaksiyalar"
kirimlari (davlat boji tranzitisiz sof daromad, sotuvchi bogʻlanmasi boʻyicha). Airtable
javob bermasa — amoCRM yutilgan sdelka narxi zaxira sifatida ishlatiladi.
"""
from __future__ import annotations

import calendar
import logging
import os
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from src.services.core.crm.stage_sla import (
    PIPELINE_ID,
    SALES_GROUP_ID,
    SELLER_NAMES,
    SELLER_TOPICS,
    ST_TALK,
    _int,
    seller_of,
)
from src.services.core.crm.staff_address import address_name

logger = logging.getLogger("SalesRNP")

ST_WON = 142
RNP_HOUR = 19
TARGETS_DB = "data/crm_dialer.db"
AIRTABLE_TABLE = os.getenv("RNP_AIRTABLE_TABLE") or "Sotuvchi natijalari"
# Airtable moliya: Tranzaksiyalar jadvali va maydonlari (ID boʻyicha — nom oʻzgarsa ham ishlaydi).
FIN_TX_TABLE = "tblrqxqIzyrvg7XpQ"
FIN_TURI = "fld7NPdhFXdh32iNY"
FIN_MONTH = "fld5rWSui6sprxSq6"  # Hisobot oyi yoki Sana dan "YYYY-MM"
FIN_NET = "fldz5Ru5dEp5bWr97"  # tranzit va kapitalsiz sof kirim
FIN_SELLER = "fldUx6X8PONUivwDI"
# Airtable "Sotuvchilar" yozuvi -> slug
FIN_SELLER_SLUG = {
    "recDbMupPcviBctAd": "rayxona",
    "recndwD6R8Wk3CNtY": "mumtozmaxal",
    "rec8fmSHRpZi5Rx9N": "shahnoza",
}
# crm_sales_targets.seller_name -> slug
_TARGET_NAME_TO_SLUG = {"rayxona": "rayxona", "mumtozmaxal": "mumtozmaxal", "shahnoza abdijabborova": "shahnoza", "shahnoza": "shahnoza"}

# (chegara soʻm, foiz) — chegaradan oshgach butun tushumga shu foiz.
BONUS_TIERS: List[Tuple[int, float]] = [
    (0, 0.03),
    (40_000_000, 0.04),
    (50_000_000, 0.05),
    (60_000_000, 0.06),
    (80_000_000, 0.07),
    (100_000_000, 0.08),
]


def get_mode() -> str:
    mode = (os.getenv("RNP_DAILY_MODE") or "shadow").strip().lower()
    return mode if mode in {"off", "shadow", "live"} else "shadow"


# --- sof funksiyalar (testlanadi) ---------------------------------------------------------

def bonus_for(revenue: float) -> int:
    rate = BONUS_TIERS[0][1]
    for threshold, r in BONUS_TIERS:
        if revenue >= threshold:
            rate = r
    return int(round(revenue * rate))


def next_tier(revenue: float) -> Optional[Tuple[int, int, int]]:
    """(keyingi chegara, yana sotish kerak, oʻsha chegaradagi bonus) yoki None (eng yuqori pogʻona)."""
    for threshold, _r in BONUS_TIERS:
        if threshold > revenue:
            return threshold, int(threshold - revenue), bonus_for(threshold)
    return None


def _status_after(ev: Dict[str, Any]) -> int:
    for item in ev.get("value_after") or []:
        st = (item or {}).get("lead_status") or {}
        if st.get("id"):
            return _int(st.get("id"))
    return 0


def compute(
    month_leads: Iterable[Dict[str, Any]],
    won_leads: Iterable[Dict[str, Any]],
    talk_lead_sellers: Dict[int, Optional[str]],
    targets: Dict[str, float],
    now: datetime,
    fin_revenue: Optional[Dict[str, int]] = None,
) -> Dict[str, Dict[str, Any]]:
    """slug -> koʻrsatkichlar. month_leads: shu oy yaratilgan; won_leads: shu oy yutilgan.

    fin_revenue berilsa (Airtable kirimlari), tushum shundan olinadi; aks holda amoCRM narxidan.
    """
    day_start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    out: Dict[str, Dict[str, Any]] = {
        slug: {"leads_today": 0, "leads_month": 0, "talks_today": 0, "won": 0, "revenue": 0, "zero_price": 0}
        for slug in SELLER_TOPICS
    }
    out["_none"] = dict(out["rayxona"])
    for ld in month_leads:
        row = out[seller_of(ld) or "_none"]
        row["leads_month"] += 1
        if _int(ld.get("created_at")) >= day_start:
            row["leads_today"] += 1
    for slug in talk_lead_sellers.values():
        out[slug or "_none"]["talks_today"] += 1
    for ld in won_leads:
        row = out[seller_of(ld) or "_none"]
        row["won"] += 1
        price = _int(ld.get("price"))
        row["revenue"] += price
        if price <= 0:
            row["zero_price"] += 1
    for slug, row in out.items():
        row["source"] = "airtable" if fin_revenue is not None else "amocrm"
        if fin_revenue is not None:
            row["revenue"] = int(fin_revenue.get(slug, 0))
        plan = float(targets.get(slug) or 0)
        rev = row["revenue"]
        row["plan"] = plan
        row["pct"] = round(rev / plan * 100, 1) if plan else 0.0
        row["forecast"] = int(rev / max(now.day, 1) * days_in_month)
        row["forecast_pct"] = round(row["forecast"] / plan * 100, 1) if plan else 0.0
        row["left"] = max(0, int(plan - rev))
        row["bonus"] = bonus_for(rev)
        row["next"] = next_tier(rev)
    return out


def _mln(v: float) -> str:
    return f"{v / 1_000_000:.1f} mln"


def _som(v: int) -> str:
    return f"{v:,} soʻm".replace(",", " ")


def _verdict(row: Dict[str, Any]) -> str:
    if not row["plan"]:
        return "reja kiritilmagan"
    if row["pct"] >= 100:
        return "✅ reja bajarildi"
    if row["forecast_pct"] >= 100:
        return "🟢 temp yaxshi — rejaga yetasiz"
    if row["forecast_pct"] >= 80:
        return "🟡 biroz orqadasiz"
    return "🔴 temp past — rejaga yetmaysiz"


def format_group(stats: Dict[str, Dict[str, Any]], now: datetime) -> str:
    lines = [f"📊 <b>RNP — {now:%d.%m.%Y}</b> (oyning {now.day}-kuni)"]
    for slug, name in SELLER_NAMES.items():
        r = stats[slug]
        lines.append(
            f"\n<b>{address_name(slug, name)}</b> — {_verdict(r)}\n"
            f"Bugun: {r['leads_today']} lid, {r['talks_today']} suhbat\n"
            f"Oy: {r['won']} sotuv, {_mln(r['revenue'])} / reja {_mln(r['plan'])} ({r['pct']}%)\n"
            f"Temp boʻyicha oy oxiri: {_mln(r['forecast'])} ({r['forecast_pct']}%)"
        )
    n = stats["_none"]
    if n["leads_today"] or n["won"]:
        lines.append(f"\nSotuvchi belgilanmagan: bugun {n['leads_today']} lid, oyda {n['won']} sotuv")
    src = stats["rayxona"].get("source")
    lines.append("\nTushum: Airtable kirimlari" if src == "airtable" else "\nTushum: amoCRM narxi (Airtable ishlamadi — zaxira)")
    zero = sum(stats[s]["zero_price"] for s in stats)
    if zero and src != "airtable":
        lines.append(f"\n⚠️ {zero} ta yutilgan sdelkada narx 0 — tushumga kirmadi. amoCRM da summani toʻldiring.")
    return "\n".join(lines)


def format_personal(slug: str, r: Dict[str, Any]) -> str:
    name = address_name(slug, SELLER_NAMES[slug])
    text = (
        f"🎯 <b>{name}, rejaga yetib boryapsizmi?</b>\n"
        f"Oy: {_mln(r['revenue'])} / {_mln(r['plan'])} ({r['pct']}%) — {_verdict(r)}\n"
        f"Rejagacha: {_mln(r['left'])}. Hozirgi bonus: {_som(r['bonus'])}"
    )
    if r["next"]:
        thr, need, b = r["next"]
        text += f"\nYana {_mln(need)} sotsangiz ({_mln(thr)}), bonus {_som(b)} boʻladi."
    if r["zero_price"] and r.get("source") != "airtable":
        text += f"\n⚠️ {r['zero_price']} ta sotuvda narx 0 — summani kiriting, aks holda bonusga kirmaydi."
    return text


# --- maʼlumot olish -----------------------------------------------------------------------

def load_targets(month: str, db_path: str = TARGETS_DB) -> Dict[str, float]:
    out: Dict[str, float] = {}
    try:
        with sqlite3.connect(db_path) as conn:
            rows = conn.execute("SELECT seller_name, target_revenue FROM crm_sales_targets WHERE month_str = ?", (month,)).fetchall()
    except sqlite3.Error as e:
        logger.warning("[RNP] targets read failed: %s", e)
        return out
    for name, rev in rows:
        slug = _TARGET_NAME_TO_SLUG.get(str(name).strip().lower())
        if slug:
            out[slug] = float(rev or 0)
    return out


async def fetch_data(amocrm: Any, now: datetime) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[int, Optional[str]]]:
    from src.services.command_center.daily_closing import _amo_get_paged

    month_start = int(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    day_start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    base = [("limit", 250), ("filter[pipeline_id]", PIPELINE_ID)]
    month_leads, ok = await _amo_get_paged(amocrm, "/api/v4/leads", base + [("filter[created_at][from]", month_start)], "leads", max_pages=20)
    if not ok:
        raise RuntimeError("amoCRM month leads fetch failed")
    won_params = [
        ("limit", 250),
        ("filter[statuses][0][pipeline_id]", PIPELINE_ID),
        ("filter[statuses][0][status_id]", ST_WON),
        ("filter[closed_at][from]", month_start),
    ]
    won, ok = await _amo_get_paged(amocrm, "/api/v4/leads", won_params, "leads", max_pages=20)
    if not ok:
        raise RuntimeError("amoCRM won leads fetch failed")
    won = [ld for ld in won if _int(ld.get("status_id")) == ST_WON and _int(ld.get("closed_at")) >= month_start]
    ev_params = [
        ("limit", 100),
        ("filter[type]", "lead_status_changed"),
        ("filter[entity]", "lead"),
        ("filter[created_at][from]", day_start),
    ]
    events, ok = await _amo_get_paged(amocrm, "/api/v4/events", ev_params, "events", max_pages=20)
    if not ok:
        raise RuntimeError("amoCRM events fetch failed")
    talk_ids = {_int(ev.get("entity_id")) for ev in events if _status_after(ev) == ST_TALK}
    talk_sellers: Dict[int, Optional[str]] = {}
    if talk_ids:
        upd, ok = await _amo_get_paged(amocrm, "/api/v4/leads", base + [("filter[updated_at][from]", day_start)], "leads", max_pages=10)
        if not ok:
            raise RuntimeError("amoCRM updated leads fetch failed")
        by_id = {_int(ld.get("id")): ld for ld in upd}
        for lid in talk_ids:
            talk_sellers[lid] = seller_of(by_id[lid]) if lid in by_id else None
    return month_leads, won, talk_sellers


# --- Airtable -----------------------------------------------------------------------------

def fin_revenue_from_records(records: Iterable[Dict[str, Any]], month: str) -> Dict[str, int]:
    """Airtable Tranzaksiyalar yozuvlaridan (returnFieldsByFieldId) sotuvchi -> oy sof kirimi."""
    out: Dict[str, int] = {slug: 0 for slug in SELLER_TOPICS}
    for rec in records:
        f = rec.get("fields") or {}
        turi = f.get(FIN_TURI)
        turi = turi.get("name") if isinstance(turi, dict) else turi
        if turi != "Kirim" or str(f.get(FIN_MONTH) or "") != month:
            continue
        for rid in f.get(FIN_SELLER) or []:
            rid = rid.get("id") if isinstance(rid, dict) else rid
            slug = FIN_SELLER_SLUG.get(str(rid))
            if slug:
                out[slug] += _int(f.get(FIN_NET))
                break
    return out


async def fetch_fin_revenue(now: datetime) -> Dict[str, int]:
    """Airtable moliyadan shu oy kirimlari. Xato boʻlsa RuntimeError (chaqiruvchi zaxiraga oʻtadi)."""
    import asyncio

    import requests

    from src import config

    key, base = config.AIRTABLE_API_KEY, config.AIRTABLE_BASE_ID
    if not key or not base:
        raise RuntimeError("Airtable sozlanmagan")
    month = now.strftime("%Y-%m")
    records: List[Dict[str, Any]] = []
    offset: Optional[str] = None
    for _ in range(20):
        params: List[Tuple[str, Any]] = [
            ("returnFieldsByFieldId", "true"),
            ("pageSize", 100),
            ("filterByFormula", "DATETIME_DIFF(TODAY(),{Sana},'days')<=70"),
        ] + [("fields[]", fid) for fid in (FIN_TURI, FIN_MONTH, FIN_NET, FIN_SELLER)]
        if offset:
            params.append(("offset", offset))
        resp = await asyncio.to_thread(
            requests.get,
            f"https://api.airtable.com/v0/{base}/{FIN_TX_TABLE}",
            headers={"Authorization": f"Bearer {key}"},
            params=params,
            timeout=30,
        )
        if getattr(resp, "status_code", 0) != 200:
            raise RuntimeError(f"Airtable kirimlar {getattr(resp, 'status_code', '?')}: {getattr(resp, 'text', '')[:200]}")
        data = resp.json()
        records.extend(data.get("records") or [])
        offset = data.get("offset")
        if not offset:
            break
    return fin_revenue_from_records(records, month)


def airtable_records(stats: Dict[str, Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    month = now.strftime("%Y-%m")
    recs = []
    for slug, name in SELLER_NAMES.items():
        r = stats[slug]
        nxt = r["next"] or (0, 0, 0)
        recs.append({"fields": {
            "Kalit": slug,
            "Sotuvchi": name,
            "Oy": month,
            "Reja": r["plan"] or None,
            "Fakt tushum": r["revenue"],
            "Sotuv soni": r["won"],
            "Bajarilish": r["pct"] / 100,
            "Rejadan qoldi": r["left"],
            "Oy oxiri prognoz": r["forecast"],
            "Hozirgi bonus": r["bonus"],
            "Keyingi pogona": nxt[0],
            "Yana sotish kerak": nxt[1],
            "Keyingi pogonada bonus": nxt[2],
            "Narxsiz sotuvlar": r["zero_price"],
            "Yangilandi": now.isoformat(),
        }})
    return recs


async def sync_airtable(stats: Dict[str, Dict[str, Any]], now: datetime) -> bool:
    import asyncio

    import requests

    from src import config

    key, base = config.AIRTABLE_API_KEY, config.AIRTABLE_BASE_ID
    if not key or not base:
        logger.info("[RNP] Airtable sozlanmagan — sinxron oʻtkazildi")
        return False
    body = {"performUpsert": {"fieldsToMergeOn": ["Kalit"]}, "typecast": True, "records": airtable_records(stats, now)}
    resp = await asyncio.to_thread(
        requests.patch,
        f"https://api.airtable.com/v0/{base}/{quote(AIRTABLE_TABLE)}",
        headers={"Authorization": f"Bearer {key}"},
        json=body,
        timeout=30,
    )
    ok = getattr(resp, "status_code", 0) == 200
    if not ok:
        logger.error("[RNP] Airtable upsert %s: %s", getattr(resp, "status_code", "?"), getattr(resp, "text", "")[:300])
    return ok


# --- ishga tushirish ----------------------------------------------------------------------

async def run_rnp(amocrm: Any, db: Any, bot: Any, now: datetime, mode: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
    from src.services.core.crm.stage_sla import _leader_chat, _send

    mode = mode or get_mode()
    result: Dict[str, Any] = {"mode": mode, "sent": 0, "airtable": False}
    if mode == "off" or (now.hour < RNP_HOUR and not force):
        return result
    if db is None or not hasattr(db, "claim_job_run"):
        from src.database import Database

        db = Database()
    day = now.strftime("%Y-%m-%d")
    job = "sales_rnp"
    if not force and not await db.claim_job_run(job, day):
        return result
    try:
        month_leads, won, talks = await fetch_data(amocrm, now)
        try:
            fin = await fetch_fin_revenue(now)
        except Exception as e:  # noqa: BLE001 — zaxira: amoCRM narxi
            logger.warning("[RNP] Airtable kirimlari olinmadi, amoCRM zaxira: %s", e)
            fin = None
        stats = compute(month_leads, won, talks, load_targets(now.strftime("%Y-%m")), now, fin)
    except Exception:
        if not force:
            await db.release_job_run(job, day)
        raise
    result["stats"] = stats
    group_text = format_group(stats, now)
    personal = {slug: format_personal(slug, stats[slug]) for slug in SELLER_TOPICS}
    result["texts"] = {"group": group_text, **personal}
    try:
        result["airtable"] = await sync_airtable(stats, now)
    except Exception as e:  # noqa: BLE001
        logger.error("[RNP] Airtable sync failed: %s", e)
    if mode == "live":
        await _send(bot, SALES_GROUP_ID, group_text)
        result["sent"] += 1
        for slug, text in personal.items():
            await _send(bot, SALES_GROUP_ID, text, SELLER_TOPICS[slug])
            result["sent"] += 1
    else:
        chat = _leader_chat()
        if chat:
            preview = "🧪 <b>RNP shadow</b> — guruhga hali yuborilmadi.\n\n" + group_text + "\n\n" + "\n\n".join(personal.values())
            await _send(bot, chat, preview[:4000])
            result["sent"] += 1
    return result
