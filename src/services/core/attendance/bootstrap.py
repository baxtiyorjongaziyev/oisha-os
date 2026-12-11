"""Birinchi ishga tushishda avtomatik sozlash (server .env/skriptsiz).

Faqat bo'sh joyni to'ldiradi: geofence yo'q bo'lsa — owner bergan ofis; xodimning grafigi
yo'q bo'lsa va ismi aniq bitta xodimga mos kelsa — ``team_schedules``. Mavjud sozlama
hech qachon ustidan yozilmaydi.
"""
from __future__ import annotations

import logging
from datetime import date

from src.services.core.attendance import admin, audit, repo
from src.services.core.attendance.team_schedules import OFFICE, TEAM_SCHEDULES

logger = logging.getLogger(__name__)
ACTOR = "auto-bootstrap"


async def run(db, today: date | None = None) -> dict:
    report = {"office": "exists", "schedules": [], "skipped": []}
    if await repo.active_geofence(db) is None:
        await admin.configure_office(db, actor=ACTOR, **OFFICE)
        report["office"] = "created"
    day = (today or date.today()).isoformat()
    report["left"] = await mark_former_staff(db)
    for item in TEAM_SCHEDULES:
        if item.get("left_on"):
            continue
        rows = await db.execute("SELECT id FROM employees WHERE is_active = 1 AND lower(name) LIKE lower(?)",
                                [f"%{item['name']}%"])
        if len(rows) != 1:
            report["skipped"].append(f"{item['name']}: {len(rows)} ta mos")
            continue
        emp_id = int(rows[0][0])
        if await repo.one(db, "SELECT 1 FROM shift_assignments WHERE employee_id = ?", [emp_id]):
            continue
        await admin.set_schedule(db, actor=ACTOR, employee_id=emp_id, weekdays=item["weekdays"],
                                 optional_weekdays=item.get("optional_weekdays"), valid_from=day)
        report["schedules"].append(item["name"])
    logger.info("[ATTENDANCE] bootstrap: %s", report)
    return report


async def mark_former_staff(db) -> list[str]:
    """Ishdan ketgan xodimni davomatda nofaol qiladi (yozuv va tarix oʻchirilmaydi)."""
    from src.services.core.crm.team_roster import get_former_staff

    marked: list[str] = []
    for member in get_former_staff():
        if member.tg_user_id is None:
            continue
        rows = await db.execute("SELECT id FROM employees WHERE telegram_id = ? AND is_active = 1",
                                [member.tg_user_id])
        for row in rows:
            emp_id = int(row[0])
            await db.execute("UPDATE employees SET is_active = 0 WHERE id = ?", [emp_id])
            await audit.log(db, actor=ACTOR, action="employee_left", entity="employee", entity_id=emp_id,
                            details={"telegram_id": member.tg_user_id, "left_on": member.left_on})
            marked.append(member.name)
    if marked:
        await db.commit()
    return marked
