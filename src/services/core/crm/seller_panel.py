"""Sotuvchi paneli: Airtable, amoCRM va Moizvonki maʼlumotidan koʼrsatkichlar.

Faqat oʼqiydi. Manba oʼqilmasa boʼlim "oʼqilmadi" boʼlib qaytadi, nol emas.
Maqsad va bonuslar: Notion "Sotuv menejeri — Job Offer" (tahrir 2026-11-18).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

TASHKENT = timezone(timedelta(hours=5))
OFFER_URL = "https://app.notion.com/p/3dd0cf5b02fa816a819fdcc6482d95b0"

# jamoa: Airtable "Jamoa" yozuvlari (Mumtozmaxal bazada ikki marta kiritilgan).
SELLERS: Dict[str, Dict[str, Any]] = {
    "rayxon": {"name": "Rayxon", "jamoa": {"recDbMupPcviBctAd"},
               "email": "rayxona@jonbranding.uz", "alias": "rayx"},
    "mumtozmaxal": {"name": "Mumtozmaxal",
                    "jamoa": {"recndwD6R8Wk3CNtY", "recCgwPlaJzIS6UcE"},
                    "email": "mumtozmaxal@jonbranding.uz", "alias": "mumtoz"},
    "shahnoza": {"name": "Shahnoza", "jamoa": {"rec8fmSHRpZi5Rx9N"},
                 "email": "shahnoza@jonbranding.uz", "alias": "shahnoza"},
}

BASE_ID = "app8xoyx1XCumYFXV"
PROJECTS_TABLE = "tblJbUobSlygSwYAI"
TX_TABLE = "tblrqxqIzyrvg7XpQ"

P_NAME = "fldF6FAkD12yb4jOr"
P_SELLER = "fldrUveBL9h6pIyqy"
P_PRICE = "fldGoqi1Loa0GH6gE"
P_PRICE_UZS = "fldejlWZu3R62uNMy"
P_PAID_UZS = "fld5OMiAzUnbJWg0y"
P_DEBT_UZS = "fldyxjBVYlz2F08RZ"
P_STAGE = "fldfyUjRLfqiRVTCN"
P_START = "fldiT4RhLgJJPqRdW"
P_DEBT_CLASS = "fldLfEDdj1nhGoTFk"
PROJECT_FIELDS = [P_NAME, P_SELLER, P_PRICE, P_PRICE_UZS, P_PAID_UZS,
                  P_DEBT_UZS, P_STAGE, P_START, P_DEBT_CLASS]

T_DATE = "fld863axodugI2UBi"
T_SELLER = "fldUx6X8PONUivwDI"
T_PROJECT = "fldaeKPD8tJsfELh0"
T_INCOME_UZS = "fldz5Ru5dEp5bWr97"  # "Xizmat tushumi UZS"
TX_FIELDS = [T_DATE, T_SELLER, T_PROJECT, T_INCOME_UZS]

# Sahifadagi jadval: (tushum chegarasi, bonus). 30 mln dan pasti sahifada ziddiyatli.
BONUS_TIERS: List[Tuple[int, int]] = [
    (100_000_000, 8_000_000), (80_000_000, 5_600_000), (60_000_000, 3_600_000),
    (50_000_000, 2_500_000), (40_000_000, 1_600_000), (30_000_000, 900_000),
]
MIN_REVENUE = 30_000_000
FIX = 2_500_000
WORK_DAYS = 25
DAILY_ANSWERED = 50
DAILY_TALK_MIN = 150
CALL_BONUS = 400_000


def month_bounds(month: str) -> Tuple[datetime, datetime]:
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=TASHKENT)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def previous_month(month: str) -> str:
    return (month_bounds(month)[0] - timedelta(days=1)).strftime("%Y-%m")


def bonus_for(revenue: float) -> Dict[str, Any]:
    """Erishilgan oxirgi pogʼona. 30 mln dan past boʼlsa bonus hisoblanmaydi."""
    nxt = None
    for threshold, bonus in BONUS_TIERS:
        if revenue >= threshold:
            return {"bonus": bonus, "tier": threshold, "next": nxt}
        nxt = {"revenue": threshold, "bonus": bonus, "left": threshold - revenue}
    return {"bonus": None, "tier": None, "next": nxt}


def _num(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _select(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or "")
    return str(value or "")


def revenue_by_month(
    transactions: Iterable[Dict[str, Any]], projects: Iterable[Dict[str, Any]], jamoa: set
) -> Dict[str, float]:
    """Real tushum: tranzaksiyadagi sotuvchi, boʼsh boʼlsa loyihaning yagona sotuvchisi."""
    project_sellers = {p["id"]: p.get("fields", {}).get(P_SELLER) or [] for p in projects}
    totals: Dict[str, float] = defaultdict(float)
    for tx in transactions:
        fields = tx.get("fields", {})
        amount, date = _num(fields.get(T_INCOME_UZS)), str(fields.get(T_DATE) or "")
        if not amount or not date:
            continue
        sellers = fields.get(T_SELLER) or []
        if not sellers:
            linked = {s for pid in fields.get(T_PROJECT) or [] for s in project_sellers.get(pid, [])}
            sellers = list(linked) if len(linked) == 1 else []
        if len(sellers) == 1 and sellers[0] in jamoa:
            totals[date[:7]] += amount
    return dict(totals)


def unlinked_projects(
    transactions: Iterable[Dict[str, Any]], projects: Iterable[Dict[str, Any]], jamoa: set, month: str
) -> Dict[str, Any]:
    """Tranzaksiyada sotuvchi bor, lekin loyihasida u yozilmagan loyihalar."""
    linked = {
        pid for tx in transactions
        if jamoa.intersection(tx.get("fields", {}).get(T_SELLER) or [])
        for pid in tx.get("fields", {}).get(T_PROJECT) or []
    }
    missing = [
        {"id": p["id"], "fields": {**p.get("fields", {}), P_SELLER: list(jamoa)}}
        for p in projects
        if p["id"] in linked and not jamoa.intersection(p.get("fields", {}).get(P_SELLER) or [])
    ]
    return project_summary(missing, jamoa, month)


def unassigned_unpriced(projects: Iterable[Dict[str, Any]]) -> List[str]:
    """Narxi boʼsh va uch sotuvchidan hech biri yozilmagan loyihalar."""
    known = set().union(*(s["jamoa"] for s in SELLERS.values()))
    return [
        str(p.get("fields", {}).get(P_NAME) or "Nomsiz")
        for p in projects
        if _num(p.get("fields", {}).get(P_PRICE)) <= 0
        and not known.intersection(p.get("fields", {}).get(P_SELLER) or [])
    ]


def project_summary(projects: Iterable[Dict[str, Any]], jamoa: set, month: str) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for record in projects:
        fields = record.get("fields", {})
        if not jamoa.intersection(fields.get(P_SELLER) or []):
            continue
        priced = _num(fields.get(P_PRICE)) > 0
        rows.append({
            "name": str(fields.get(P_NAME) or "Nomsiz"),
            "stage": _select(fields.get(P_STAGE)),
            "start": str(fields.get(P_START) or ""),
            "price": _num(fields.get(P_PRICE_UZS)) if priced else None,
            "paid": _num(fields.get(P_PAID_UZS)),
            # Narx boʼsh boʼlsa qarz nomaʼlum: nol deb koʼrsatilmaydi.
            "debt": _num(fields.get(P_DEBT_UZS)) if priced else None,
            "debt_class": _select(fields.get(P_DEBT_CLASS)),
        })
    in_month = [r for r in rows if r["start"].startswith(month)]
    return {
        "count": len(rows),
        "sales_month": sum(r["price"] or 0 for r in in_month),
        "sales_month_count": len(in_month),
        "sales_month_unpriced": sum(1 for r in in_month if r["price"] is None),
        "no_start_date": sum(1 for r in rows if not r["start"]),
        "sales_all": sum(r["price"] or 0 for r in rows),
        "paid_all": sum(r["paid"] for r in rows),
        "debt_all": sum(r["debt"] or 0 for r in rows),
        "unpriced": [r for r in rows if r["price"] is None],
        "debtors": sorted((r for r in rows if r["debt"]), key=lambda r: -r["debt"]),
    }


def call_summary(calls: Iterable[Dict[str, Any]], email: str) -> Dict[str, Any]:
    """Kunlik KPI: javob bergan noyob mijozlar va jami suhbat daqiqasi."""
    clients: Dict[str, set] = defaultdict(set)
    seconds: Dict[str, int] = defaultdict(int)
    total = 0
    for call in calls:
        if str(call.get("user_account") or "").lower() != email:
            continue
        total += 1
        if not int(call.get("answered") or 0) or not call.get("start_time"):
            continue
        day = datetime.fromtimestamp(int(call["start_time"]), TASHKENT).strftime("%Y-%m-%d")
        phone = "".join(c for c in str(call.get("client_number") or "") if c.isdigit())[-9:]
        if phone:
            clients[day].add(phone)
        seconds[day] += int(call.get("duration") or 0)
    days = [
        {"day": day, "answered": len(clients.get(day, ())), "minutes": seconds.get(day, 0) // 60}
        for day in sorted(set(clients) | set(seconds))
    ]
    answered_days = sum(1 for d in days if d["answered"] >= DAILY_ANSWERED)
    talk_days = sum(1 for d in days if d["minutes"] >= DAILY_TALK_MIN)
    return {
        "calls": total,
        "answered": sum(d["answered"] for d in days),
        "minutes": sum(seconds.values()) // 60,
        "answered_days": answered_days,
        "talk_days": talk_days,
        "answered_bonus": CALL_BONUS if answered_days >= WORK_DAYS else 0,
        "talk_bonus": CALL_BONUS if talk_days >= WORK_DAYS else 0,
        "days": days,
    }


def lead_summary(
    open_leads: Iterable[Dict[str, Any]],
    closed_leads: Iterable[Dict[str, Any]],
    enum_id: int,
    stages: Dict[int, str],
    now_ts: int,
    lead_enum,
    won_status: int,
) -> Dict[str, Any]:
    mine = [lead for lead in open_leads if lead_enum(lead) == enum_id]
    closed = [lead for lead in closed_leads if lead_enum(lead) == enum_id]
    won = [lead for lead in closed if lead.get("status_id") == won_status]
    by_stage = {title: 0 for title in stages.values()}
    for lead in mine:
        title = stages.get(lead.get("status_id"))
        if title:
            by_stage[title] += 1
    return {
        "open": len(mine),
        "by_stage": by_stage,
        "no_task": sum(1 for lead in mine if not lead.get("closest_task_at")),
        "overdue": sum(1 for lead in mine if 0 < (lead.get("closest_task_at") or 0) < now_ts),
        "won": len(won),
        "lost": len(closed) - len(won),
        "win_rate": round(100 * len(won) / len(closed), 1) if closed else None,
    }
