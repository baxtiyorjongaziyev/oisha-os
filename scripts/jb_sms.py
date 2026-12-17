"""JonBranding internal SMS console. Start with python -m scripts.jb_sms."""

import asyncio
import csv
import hashlib
import io
import re
import sqlite3
from pathlib import Path

from src.services.core.sms_gateway_client import SmsGatewayClient, SmsGatewayError


def database(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS blocked(phone TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS attempts(
        campaign TEXT, phone TEXT, status TEXT, reference TEXT,
        created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(campaign,phone))""")
    return db


def normalize(value):
    digits = re.sub(r"[\s()-]", "", value or "")
    if not re.fullmatch(r"(?:\+?998)?[0-9]{9}", digits):
        raise ValueError("Telefon raqamini tekshiring")
    return "+998" + digits[-9:]


def block(db, value):
    with db:
        db.execute("INSERT OR IGNORE INTO blocked VALUES (?)", (normalize(value),))


def prepare(db, raw, template, segment):
    template = template.strip()
    if not template or re.search(r"[{}]", template.replace("{ism}", "")):
        raise ValueError("Matn kiriting. Faqat {ism} belgisi mumkin.")
    reader = csv.DictReader(io.StringIO(raw), strict=True)
    fields = reader.fieldnames or []
    if set(fields) != {"telefon", "ism", "guruh", "rozilik"} or len(fields) != 4:
        raise ValueError("CSV ustunlari: telefon,ism,guruh,rozilik")
    eligible = {}
    denied = {r[0] for r in db.execute("SELECT phone FROM blocked")}
    count = 0
    for row in reader:
        count += 1
        if None in row or None in row.values():
            raise ValueError(f"CSV qatorini tekshiring: {reader.line_num}")
        phone = normalize(row["telefon"])
        if row["rozilik"].strip().lower() != "ha":
            denied.add(phone)
        elif not segment or segment == row["guruh"].strip():
            eligible.setdefault(phone, row["ism"].strip())
    jobs = []
    key = hashlib.sha256(template.encode()).hexdigest()
    for phone, name in eligible.items():
        if (
            phone in denied
            or db.execute(
                "SELECT 1 FROM attempts WHERE campaign=? AND phone=?", (key, phone)
            ).fetchone()
        ):
            continue
        if "{ism}" in template and not name:
            raise ValueError("Ismi kiritilmagan kontakt bor")
        message = template.replace("{ism}", name)
        if len(message.encode("utf-16-le")) > 960:
            raise ValueError("SMS matnini qisqartiring")
        jobs.append((key, phone, message))
    return jobs, count - len(jobs)


async def dispatch(db, client, jobs, stopped, progress):
    if not client.config.is_ready or not client.config.base_url.startswith("https://"):
        raise ValueError("SMS Gateway ulanmagan yoki HTTPS sozlanmagan")
    for key, phone, message in jobs:
        if stopped():
            break
        with db:
            claim = db.execute(
                """INSERT OR IGNORE INTO attempts(campaign,phone,status)
                SELECT ?,?, 'unknown' WHERE NOT EXISTS
                (SELECT 1 FROM blocked WHERE phone=?)""",
                (key, phone, phone),
            )
        if not claim.rowcount:
            continue
        try:
            result = await client.send_sms(phone, message)
        except (SmsGatewayError, OSError, TimeoutError):
            break
        if not (
            result.ok and 200 <= (result.status_code or 0) < 300 and result.message_id
        ):
            break
        with db:
            db.execute(
                """UPDATE attempts SET status='accepted', reference=?
                WHERE campaign=? AND phone=?""",
                (result.message_id, key, phone),
            )
        progress()
        await asyncio.sleep(1)


def main():
    import tkinter as tk
    from tkinter import filedialog, ttk

    root = tk.Tk()
    root.title("JonBranding    /    SMS")
    root.geometry("700x630")
    panel = ttk.Frame(root, padding=24)
    panel.pack(fill="both", expand=True)
    db = database(Path.home() / ".jb-sms.sqlite3")
    client = SmsGatewayClient()
    ttk.Label(panel, text="SMS kampaniya", font=("Segoe UI", 20, "bold")).pack(
        anchor="w"
    )
    state = (
        "Gateway sozlangan"
        if client.config.is_ready
        else "Gateway ulanmagan · Sinov rejimi"
    )
    ttk.Label(panel, text=state).pack(anchor="w", pady=6)
    source = tk.StringVar()

    def choose():
        source.set(filedialog.askopenfilename(filetypes=[("CSV", "*.csv")]))

    ttk.Button(panel, text="CSV tanlash", command=choose).pack(anchor="w")
    ttk.Label(panel, textvariable=source, wraplength=610).pack(anchor="w")
    ttk.Label(
        panel, text="CSV: telefon,ism,guruh,rozilik   ·   Rozilik uchun ha yoziladi"
    ).pack(anchor="w")
    ttk.Label(panel, text="Guruh (boʻsh qolsa, barcha guruhlar)").pack(
        anchor="w", pady=6
    )
    segment = ttk.Entry(panel)
    segment.pack(fill="x")
    ttk.Label(panel, text="Xabar   ·   Ism uchun {ism} yozing").pack(anchor="w", pady=6)
    body = tk.Text(panel, height=5, font=("Segoe UI", 12), wrap="word")
    body.pack(fill="x")
    summary = tk.StringVar()
    ttk.Label(panel, textvariable=summary, wraplength=610).pack(anchor="w", pady=6)
    controls(root, panel, db, client, source, segment, body, summary)
    root.mainloop()
    db.close()


def controls(root, panel, db, client, source, segment, body, summary):
    from tkinter import messagebox, ttk

    stop = []

    def suppress():
        try:
            block(db, number.get())
            summary.set("Raqam keyingi yuborishlardan chiqarildi")
        except ValueError as exc:
            messagebox.showerror("Raqam", str(exc))

    def preview():
        try:
            raw = Path(source.get()).read_text(encoding="utf-8-sig")
            jobs, skipped = prepare(
                db, raw, body.get("1.0", "end"), segment.get().strip()
            )
        except (OSError, ValueError, csv.Error) as exc:
            messagebox.showerror("CSV va matnni tekshiring", str(exc))
            return
        summary.set(f"Tanlandi: {len(jobs)}   ·   Oʻtkazib yuborildi: {skipped}")
        if not jobs:
            return
        sample = f"{summary.get()}\n\nBirinchi xabar:\n{jobs[0][2]}"
        if not client.config.is_ready:
            messagebox.showinfo("Sinov · SMS yuborilmaydi", sample)
            return
        if not messagebox.askyesno(
            "Pulli SMS", sample + "\n\nHozir yuborilsinmi?", default="no"
        ):
            return
        stop.clear()
        start.configure(state="disabled")
        loop = asyncio.new_event_loop()
        done = []
        task = loop.create_task(
            dispatch(db, client, jobs, lambda: bool(stop), lambda: done.append(1))
        )

        def tick():
            loop.call_soon(loop.stop)
            loop.run_forever()
            summary.set(f"Gateway qabul qildi: {len(done)} / {len(jobs)}")
            if not task.done():
                root.after(30, tick)
                return
            loop.close()
            start.configure(state="normal")
            if task.exception() or len(done) != len(jobs):
                summary.set(summary.get() + " · Toʻxtadi. Gateway tarixini tekshiring.")

        tick()

    start = ttk.Button(panel, text="Koʻrib chiqish", command=preview)
    start.pack(fill="x")
    ttk.Button(
        panel, text="Yuborishni toʻxtatish", command=lambda: stop.append(True)
    ).pack(fill="x")
    ttk.Label(panel, text="SMS olishni rad etgan mijoz raqami").pack(anchor="w", pady=6)
    number = ttk.Entry(panel)
    number.pack(fill="x")
    ttk.Button(panel, text="Roʻyxatdan chiqarish", command=suppress).pack(anchor="w")


if __name__ == "__main__":
    main()
