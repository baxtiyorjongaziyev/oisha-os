"""JonBranding internal assignments. All timestamps are Tashkent wall time."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB = Path("data/delegation.db")
FMT = "%Y-%m-%d %H:%M"
STEPS = {
    "ol": ({"yangi"}, "olindi"),
    "tushundim": ({"olindi"}, "aniqlandi"),
    "roziman": ({"aniqlandi"}, "kelishildi"),
    "boshladim": ({"kelishildi", "toʻsiq"}, "ishda"),
    "topshirdim": ({"ishda"}, "tekshiruvda"),
    "qaytar": ({"tekshiruvda"}, "olindi"),
    "qabul": ({"tekshiruvda"}, "yopildi"),
}
GUIDE = {
    "yangi": "ol",
    "olindi": "tushundim Natija, mezon va rejangiz",
    "aniqlandi": "roziman",
    "kelishildi": "boshladim Birinchi qadam",
    "ishda": "topshirdim Natija va dalil",
    "toʻsiq": "boshladim Yechim va keyingi qadam",
    "tekshiruvda": "qabul Tekshiruv xulosasi yoki qaytar Kamchilik",
}


def now():
    return datetime.now(timezone(timedelta(hours=5))).replace(tzinfo=None, second=0, microsecond=0)


def deadline(value, when):
    try:
        date = datetime.strptime(value, FMT)
        if date > when:
            return date.strftime(FMT)
    except ValueError:
        pass
    raise ValueError("Kelajakdagi muddatni YYYY-MM-DD HH:MM shaklida yozing (Toshkent).")


def connect():
    DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY, boss INTEGER, worker INTEGER, name TEXT,
            due TEXT, goal TEXT, criteria TEXT, state TEXT, changed TEXT, reminded TEXT);
        CREATE TABLE IF NOT EXISTS history(
            job INTEGER, actor INTEGER, stamp TEXT, action TEXT, note TEXT,
            request TEXT UNIQUE);
    """)
    db.execute("BEGIN IMMEDIATE")
    return db


def change(row, actor, action, note, when):
    state, due = row["state"], row["due"]
    manager = actor == row["boss"]
    if state == "yopildi" or manager != (action in {"qaytar", "qabul", "muddat", "izoh"}):
        raise ValueError("Bu amal sizga yoki joriy bosqichga mos emas.")
    if action not in {"ol", "roziman"} and (
        len(note.strip()) < 4 or note.lower().strip(" .!") in {"tayyor", "bajarildi", "tushundim", "qildim"}
    ):
        raise ValueError("Batafsil izoh yoki natija dalilini yozing.")
    if action == "muddat":
        return "olindi", deadline(note, when)
    if action in {"savol", "izoh"} and state != "tekshiruvda":
        return ("savol" if action == "savol" else "olindi"), due
    if action == "tosiq" and state in {"kelishildi", "ishda", "toʻsiq"}:
        return "toʻsiq", due
    allowed, target = STEPS.get(action, (set(), None))
    if state not in allowed:
        raise ValueError("Avval joriy bosqichni yakunlang.")
    if action == "roziman" and due <= when.strftime(FMT):
        raise ValueError("Muddat oʻtgan. Savol orqali yangi muddat taklif qiling.")
    return target, due


def card(db, row, stamp):
    i, state = row["id"], row["state"]
    late = " · MUDDAT OʻTDI" if row["due"] <= stamp and state != "yopildi" else ""
    events = db.execute("SELECT * FROM history WHERE job=? ORDER BY rowid DESC LIMIT 4", (i,))
    history = "\n".join(f"{e['stamp']} {e['action']} {e['note']}" for e in reversed(list(events)))
    guide = GUIDE.get(state, "izoh Aniqlik kiriting")
    role = "Rahbar" if state in {"savol", "tekshiruvda"} else "Ijrochi"
    hint = "" if state == "yopildi" else f"\n{role} → /v {i} {guide}\nYordam /vazifa"
    if state == "toʻsiq":
        hint = f"\nRahbar yordam beradi. Yechilgach ijrochi → /v {i} {guide}"
    return (f"#{i} · {row['name']} · {state}{late}\n{row['goal']}\n"
            f"Mezon — {row['criteria']}\nToshkent — {row['due']}\n{history}{hint}")


def check_training(db, row, action, note, stamp, request):
    """Only the explicit training exercise has an objective automatic check."""
    if action != "topshirdim" or not row["goal"].startswith("SINOV-7 "):
        return
    if row["criteria"] != "Kartadagi muddatni YYYY-MM-DD HH:MM shaklida yozing":
        return
    if note != row["due"]:
        raise ValueError("Muddat mos kelmadi. /v ID topshirdim YYYY-MM-DD HH:MM")
    db.execute("UPDATE jobs SET state='yopildi' WHERE id=?", (row["id"],))
    db.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (
        row["id"], 0, stamp, "avto-qabul", "Oisha muddat mosligini tekshirdi", "auto:" + request,
    ))


def process(actor, request, *, new=None, job=0, action="", note="", page=0):
    when = now()
    stamp = when.strftime(FMT)
    with closing(connect()) as db, db:
        if new or action:
            if db.execute("SELECT 1 FROM history WHERE request=?", (request,)).fetchone():
                return None, "Bu xabar qayta ishlangan. /nazorat"
        if new:
            worker, name, date, goal, criteria = new
            due = deadline(date, when)
            if actor == worker or not goal or not criteria:
                raise ValueError("Boshqa ijrochi, natija va mezonni belgilang.")
            job = db.execute("INSERT INTO jobs VALUES(NULL,?,?,?,?,?,?,'yangi',?,NULL)",
                             (actor, worker, name, due, goal, criteria, stamp)).lastrowid
            action, note = "berildi", due
        if not job:
            rows = db.execute("""SELECT * FROM jobs WHERE ? IN (boss,worker)
                AND state != 'yopildi' ORDER BY due,id LIMIT 11 OFFSET ?""", (actor, page*10)).fetchall()
            lines = [f"#{r['id']} {r['name']} {r['due']} {r['state']} "
                     f"{'⚠️' if r['due'] <= stamp else ''} {r['goal'][:55]}" for r in rows[:10]]
            if len(rows) > 10:
                lines.append(f"/nazorat {page+2}")
            return None, "\n".join(lines + ["Tafsilot /v ID"]) if rows else "Bu sahifada ochiq vazifa yoʻq."
        query = "SELECT * FROM jobs WHERE id=? AND ? IN (boss,worker)"
        row = db.execute(query, (job, actor)).fetchone()
        if not row:
            raise ValueError("Vazifa topilmadi.")
        if action and not new:
            state, due = change(row, actor, action, note, when)
            db.execute("UPDATE jobs SET state=?, due=?, changed=?, reminded=NULL WHERE id=?",
                       (state, due, stamp, job))
        if action:
            db.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (job, actor, stamp, action, note, request))
            check_training(db, row, action, note, stamp, request)
        peer = row["worker"] if actor == row["boss"] else row["boss"]
        return peer if action else None, card(db, db.execute(query, (job, actor)).fetchone(), stamp)
