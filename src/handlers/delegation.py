"""Private Telegram commands for the JonBranding delegation protocol."""
import asyncio
import logging
from contextlib import closing, suppress
from datetime import timedelta

from src.services.core import delegation as d
from src.services.core.crm.team_roster import get_active_staff

LOG = logging.getLogger(__name__)
HELP = """Rahbar /vazifa kalit | YYYY-MM-DD HH:MM | natija | qabul mezoni
/nazorat — ochiq ishlar, /v ID — karta
Ijrochi /v ID ol → tushundim [reja] → roziman → boshladim [qadam] → topshirdim [dalil]
/v ID savol [savol yoki taklif]
/v ID tosiq [sabab va kerakli yordam]
Rahbar /v ID izoh [javob], muddat [yangi sana va vaqt], qaytar [kamchilik] yoki qabul [tekshiruv xulosasi]
Har bir amalni alohida /v ID bilan yozing."""
OPTIONS = {"parse_mode": None, "disable_web_page_preview": True}


def roster():
    return {int(m.tg_user_id): {"key": m.slug, "name": m.name}
            for m in get_active_staff(include_owner=False) if m.tg_user_id and int(m.tg_user_id) > 0}


def command(actor, request, cmd, args, admin):
    team = roster()
    if not admin(actor) and actor not in team:
        return None, "Faqat jamoa uchun."
    if len(args) > 400:
        raise ValueError("400 belgigacha yozing.")
    if cmd == "vazifa":
        if not admin(actor):
            return None, HELP
        if not args:
            names = "\n".join(f"{m['key']} — {m['name']}" for m in team.values())
            return None, HELP + "\n" + (names or "Telegram ID biriktirilgan xodim topilmadi.")
        fields = [s.strip() for s in args.split("|")]
        ids = [uid for uid, m in team.items() if m["key"] == fields[0]]
        if len(fields) != 4 or len(ids) != 1:
            raise ValueError("Kalit va maydonlarni tekshiring. /vazifa")
        uid = ids[0]
        return d.process(actor, request, new=(uid, team[uid]["name"], *fields[1:]))
    if cmd == "nazorat":
        if args and not valid_id(args):
            raise ValueError("/nazorat 1")
        return d.process(actor, request, page=int(args or 1)-1)
    parts = args.split(maxsplit=2)
    if not parts or not valid_id(parts[0]):
        raise ValueError("/v ID amal izoh")
    num, action, note = (parts + ["", ""])[:3]
    return d.process(actor, request, job=int(num), action=action, note=note)


def valid_id(value):
    return value.isdecimal() and len(value) <= 10 and int(value) > 0


async def notify(bot, uid, body, admin):
    try:
        if admin(uid) or uid in await asyncio.to_thread(roster):
            await bot.send_message(uid, body, **OPTIONS)
            return True
    except Exception as exc:
        LOG.warning("Delegation notification failed: %s", type(exc).__name__)
    return False


def alerts():
    when = d.now()
    if not d.DB.exists() or not 9 <= when.hour < 19 or when.weekday() == 6:
        return []
    today = when.strftime("%Y-%m-%d")
    stamp = when.strftime(d.FMT)
    cutoff = (when - timedelta(hours=2)).strftime(d.FMT)
    result = []
    with closing(d.connect()) as db, db:
        rows = db.execute("""SELECT * FROM jobs WHERE state != 'yopildi'
            AND (reminded IS NULL OR reminded < ?) AND
            (due <= ? OR (changed <= ? AND state != 'ishda')) LIMIT 20""", (today, stamp, cutoff))
        for r in rows.fetchall():
            targets = [r["boss"]]
            if r["state"] not in {"tekshiruvda", "savol", "toʻsiq"}:
                targets.append(r["worker"])
            result.append((targets, d.card(db, r, stamp)))
            db.execute("UPDATE jobs SET reminded=? WHERE id=?", (today, r["id"]))
    return result


async def monitor(bot, admin):
    while True:
        try:
            for targets, body in await asyncio.to_thread(alerts):
                for uid in targets:
                    await notify(bot, uid, "Eslatma\n" + body, admin)
                    await asyncio.sleep(1)
        except Exception:
            LOG.exception("Delegation reminder check failed")
        await asyncio.sleep(600)


def register(dp, admin):
    from aiogram import F
    from aiogram.filters import Command

    task = None

    async def start(bot):
        nonlocal task
        if task is None or task.done():
            task = asyncio.create_task(monitor(bot, admin))

    async def stop():
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def handle(message, command):
        uid = message.from_user.id
        if message.chat.id != uid or message.from_user.is_bot:
            return
        try:
            peer, body = await asyncio.to_thread(
                run_command, uid, f"{uid}:{message.message_id}", command.command,
                (command.args or "").strip(), admin)
            if peer and not await notify(message.bot, peer, body, admin):
                body += "\n⚠️ Saqlandi. Ikkinchi tomonga yetkazish tasdiqlanmadi."
        except ValueError as exc:
            body = str(exc)
        await message.answer(body, **OPTIONS)

    run_command = command
    dp.message.register(handle, F.chat.type == "private", Command("vazifa", "v", "nazorat"))
    dp.startup.register(start)
    dp.shutdown.register(stop)
