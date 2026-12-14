"""Oisha server hourly KPI report. Missing CRM evidence stays unknown."""
import argparse
import os
import sys
from pathlib import Path
from datetime import datetime, timedelta
from html import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.daily_sales_calls_report import (
    TASHKENT, _api_url, send_telegram, split_message,
)
from src.services.call_analytics.moizvonki_roster import (
    load_excludes, load_roster, unmapped_accounts,
)
from src.services.call_analytics.sales_control import (
    FIRST_CONTACT_MIN, UNASSIGNED, SellerCrm, fetch_crm_outcomes, phone_summary,
)
from src.services.call_analytics.seller_ownership import OWNERSHIP_DAYS, ownership_mode, run_ownership
import requests


def fetch(start, end):
    rows, seen, offset = [], set(), 0
    for _ in range(200):
        response = requests.post(_api_url(os.environ.get('MOIZVONKI_DOMAIN')),
            json={'user_name': os.environ['MOIZVONKI_EMAIL'],
                  'api_key': os.environ['MOIZVONKI_API_KEY'], 'action': 'calls.list',
                  'from_date': start, 'to_date': end, 'max_results': 100,
                  'from_offset': offset, 'supervised': 1}, timeout=45)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('results'), list) or data.get('error'):
            raise ValueError('Moizvonki response incomplete')
        for call in data['results']:
            key = str(call.get('id') or call.get('call_id') or (call.get('user_account'), call.get('start_time'), call.get('client_number'), call.get('direction')))
            if key not in seen:
                seen.add(key)
                if start <= int(call.get('start_time') or 0) < end:
                    rows.append(call)
        if not data.get('results_remains'):
            return rows
        nxt = int(data.get('results_next_offset') or 0)
        if nxt <= offset or not data['results']:
            raise ValueError('Moizvonki pagination incomplete')
        offset = nxt
    raise ValueError('Moizvonki page limit reached')


AMO_LEAD_URL = 'https://jonbranding.amocrm.ru/leads/detail/'
MAX_PENDING = 8


def _crm_lines(row, plan=True):
    """amoCRM natijasi qatorlari; row=None -> tekshirilmagan."""
    if row is None:
        return ['Uchrashuv: tekshirilmagan / 3. Sotuv: tekshirilmagan / 1 (amoCRM oʻqilmadi).']
    lines = []
    if plan:
        lines.append(f"Uchrashuv: {row.meetings}/3 · Sotuv: {row.sales}/1 (amoCRM, bugun bosqichga oʻtgan).")
    elif row.meetings or row.sales:
        lines.append(f"Uchrashuv: {row.meetings} · Sotuv: {row.sales}.")
    if row.new_leads:
        avg = row.avg_touch
        avg_txt = f" · oʻrtacha {avg:.0f} daq." if avg is not None else ''
        fresh_txt = f" · {row.fresh} tasi hali 15 daqiqa ichida" if row.fresh else ""
        lines.append(f"Yangi lidlar: {row.new_leads} · {FIRST_CONTACT_MIN} daqiqada aloqa: {row.fast}/{row.due}{avg_txt}{fresh_txt}")
    for lid, name, mins in row.waiting[:MAX_PENDING]:
        lines.append(f'⚠️ Aloqa kutmoqda: <a href="{AMO_LEAD_URL}{lid}">{escape(name)}</a> — {mins} daq.')
    if len(row.waiting) > MAX_PENDING:
        lines.append(f"… yana {len(row.waiting) - MAX_PENDING} ta lid aloqa kutmoqda")
    return lines


# Timer bilan bir xil (deploy/systemd/oisha-sales-hourly.timer): 13:05 da ishlamaydi.
RUN_HOURS = (10, 11, 12, 14, 15, 16, 17, 18, 19)


def ownership_window_start(end):
    """Oldingi ishga tushish soati: 14:00 da 12:00 dan, birinchi ishda 09:00 dan."""
    prev = [h for h in RUN_HOURS if h < end.hour]
    return end.replace(hour=prev[-1] if prev else 9)


def _lead(lid, name):
    return f'<a href="{AMO_LEAD_URL}{lid}">{escape(name)}</a>'


def ownership_lines(items, display):
    """15 kunlik qoida boʻlimi; items=None -> tekshirilmagan."""
    title = "\n<b>Lid egaligi (15 kun qoidasi)</b>"
    if items is None:
        return [title, "amoCRM oʻqilmadi, tekshirilmagan."]
    if not items:
        return []

    def who(slug):
        return escape(display.get(slug, slug))

    limit = MAX_PENDING * 2
    lines = [title]
    for it in items[:limit]:
        lead = _lead(it.lead_id, it.lead_name)
        if it.kind in ("assigned", "reassigned"):
            was = "boʻsh edi" if it.kind == "assigned" else f"{who(it.previous)} edi, {OWNERSHIP_DAYS} kundan ortiq aloqa yoʻq"
            if it.applied:
                lines.append(f"✅ {lead} → {who(it.seller)} ({was}).")
            elif it.failed:
                lines.append(f"❗ {lead}: {who(it.seller)} ga oʻtkazib boʻlmadi ({was}). Qoʻlda oʻzgartiring.")
            else:
                lines.append(f"🔎 {lead}: {who(it.seller)} ga oʻtishi kerak ({was}). Maydon oʻzgartirilmadi.")
        elif it.kind == "kept":
            lines.append(f"ℹ️ {lead}: {who(it.seller)} gaplashdi, lid {who(it.previous)} niki "
                         f"(oxirgi aloqa {it.days} kun oldin). Sotuvchi oʻzgarmadi.")
        elif it.kind == "early_change":
            lines.append(f"⚠️ {lead}: «Sotuvchi» {who(it.previous)} → {who(it.seller)} qoʻlda oʻzgartirildi, "
                         f"lekin oxirgi aloqa {it.days} kun oldin edi ({OWNERSHIP_DAYS} kun oʻtmagan).")
    if len(items) > limit:
        lines.append(f"… yana {len(items) - limit} ta")
    return lines


def render(calls, names, end, unmapped=None, crm=None, ownership=()):
    """crm: {slug: SellerCrm} yoki None (amoCRM oʻqilmadi)."""
    grouped = {}
    for account, name in names.items():
        grouped.setdefault(name, set()).add(account.lower())
    parts = [f'<b>Sotuv nazorati · {end:%d.%m.%Y %H:%M}</b>',
             'Kunlik reja: 50 ta ≥3 daqiqalik suhbat · 3 uchrashuv · 1 sotuv.',
             f"Qoida: yangi lid tushishi bilan {FIRST_CONTACT_MIN} daqiqa ichida qoʻngʻiroq."]
    hour_start = int((end - timedelta(hours=1)).timestamp())
    roster_accounts = {a for accs in grouped.values() for a in accs}
    team_calls = [c for c in calls if str(c.get('user_account', '')).lower() in roster_accounts]
    for name, accounts in grouped.items():
        day = [c for c in calls if str(c.get('user_account', '')).lower() in accounts]
        hour = [c for c in day if int(c.get('start_time') or 0) >= hour_start]
        answered = [c for c in day if str(c.get('answered')) == '1']
        solid = sum(int(c.get('duration') or 0) >= 180 for c in answered)
        spoken = [c for c in hour if str(c.get('answered')) == '1']
        ph = phone_summary(day, team_calls)
        parts += [f'\n<b>{escape(name)}</b>',
                  f'Soatda: {len(hour)} urinish · {len(spoken)} javobli suhbat · {sum(int(c.get("duration") or 0) for c in spoken)/60:.1f} daqiqa.',
                  f'Kun boshidan: {len(day)} urinish · {len(answered)} javobli · {sum(int(c.get("duration") or 0) for c in answered)/60:.1f} daqiqa.',
                  f"Mijozlar: {ph.clients} ta raqam · {ph.reached} tasi bilan gaplashildi"
                  + (f" ({ph.recovered} tasi qayta qoʻngʻiroqda)" if ph.recovered else '')
                  + f" · {len(ph.pending)} tasi hali javob bermadi.",
                  f'≥3 daqiqa: {solid}/50 · qoldi: {max(0,50-solid)}.']
        slugs = sorted(a.split('@')[0] for a in accounts)
        slug = next((x for x in slugs if crm and x in crm), slugs[0])
        parts += _crm_lines(None if crm is None else crm.get(slug, SellerCrm()))
        for c in spoken:
            who = c.get('client_name') or c.get('client_number') or 'Mijoz nomi noma’lum'
            parts.append(f'• {escape(str(who))} — {int(c.get("duration") or 0)/60:.1f} daq.')
        if ph.pending:
            parts.append('Qayta qoʻngʻiroq qiling:')
            for p in ph.pending[:MAX_PENDING]:
                kind = 'kiruvchi, javobsiz' if p['incoming'] else f"{p['attempts']} urinish"
                parts.append(f"↻ {escape(str(p['name']))} — {kind}, oxirgisi {datetime.fromtimestamp(p['last_ts'], TASHKENT):%H:%M}")
            if len(ph.pending) > MAX_PENDING:
                parts.append(f'… yana {len(ph.pending) - MAX_PENDING} ta')
    orphan = (crm or {}).get(UNASSIGNED)
    if orphan and (orphan.new_leads or orphan.meetings or orphan.sales):
        parts.append('\n<b>Sotuvchi belgilanmagan lidlar</b>')
        parts += _crm_lines(orphan, plan=False)
        for lid, lead_name in orphan.won:
            parts.append(f'❗ Sotuvchisiz sotuv: <a href="{AMO_LEAD_URL}{lid}">{escape(lead_name)}</a> — «Sotuvchi» maydonini toʻldiring.')
    display = {a.split('@')[0]: n for a, n in names.items()}
    parts += ownership_lines(ownership, display)
    if unmapped:
        parts.append('\n<b>Ro‘yxatda yo‘q akkauntlar</b> (hisobotga kirmadi, config/moizvonki_roster.json ga qo‘shing):')
        for account, count in sorted(unmapped.items(), key=lambda item: (-item[1], item[0])):
            parts.append(f'• {escape(account)} — {count} qo‘ng‘iroq')
    parts += ['\nManba: Moizvonki (qoʻngʻiroqlar) va amoCRM Sotuv voronkasi («Sotuvchi» maydoni). '
              'Suhbat davomiyligi sifat yoki sotuv isboti emas.',
              'Tavsiya: har suhbat oxirida keyingi qadam va vaqtni kelishing; bu umumiy tavsiya.']
    return '\n'.join(parts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    end = datetime.now(TASHKENT).replace(minute=0, second=0, microsecond=0)
    start = end.replace(hour=9)
    names = load_roster()
    if not names:
        raise ValueError('Roster unavailable: config/moizvonki_roster.json')
    calls = fetch(int(start.timestamp()), int(end.timestamp()))
    exclude = [os.environ.get('MOIZVONKI_EMAIL', ''), *load_excludes()]
    crm = fetch_crm_outcomes(int(end.replace(hour=0).timestamp()), int(end.timestamp()))
    ownership = []
    if ownership_mode() != 'off':
        account_slugs = {a: a.split('@')[0] for a in names}
        display = {a.split('@')[0]: n for a, n in names.items()}
        mode = ownership_mode() if not args.dry_run else 'report'
        ownership = run_ownership(calls, account_slugs, int(ownership_window_start(end).timestamp()),
                                  int(end.timestamp()), display=display, mode=mode)
    text = render(calls, names, end, unmapped_accounts(calls, names, exclude), crm, ownership)
    if args.dry_run:
        print(text)
        return
    for part in split_message(text):
        send_telegram(os.environ['BOT_TOKEN'], '-1003854308552', part, '115')
    print('Hourly report sent')


if __name__ == '__main__':
    main()
