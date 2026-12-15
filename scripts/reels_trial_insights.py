#!/usr/bin/env python3
"""Instagram Trial reels insights: 24h/72h snapshot + A/B/C gʼolib tavsiyasi.

Har kuni systemd timer (oisha-reels-insights.timer) ishga tushiradi.
1. /{ig_user}/media dan reels roʼyxati.
2. 24 va 72 soatdan oshgan reelsga bir martalik snapshot:
   views, reach, saved, shares, total_interactions,
   ig_reels_avg_watch_time, ig_reels_video_view_total_time.
3. Bir rubrikaning variantlari (caption birinchi qatori bir xil, yoki
   data/reels_groups.json dagi shortcode roʼyxati) guruhlanadi:
   - avg watch time boʼyicha;
   - farq <10% boʼlsa reach boʼyicha;
   - gʼolib reach <300 boʼlsa - shovqin, gʼolib yoʼq.
4. Ownerʼga Telegram hisobot (BOT_TOKEN -> OWNER_ID).

Saqlash: data/reels_insights.json. Token hech qayerga yozilmaydi.
Env: META_PAGE_ACCESS_TOKEN, META_INSTAGRAM_USER_ID, META_GRAPH_API_VERSION,
     BOT_TOKEN, OWNER_ID (yoki REELS_REPORT_CHAT_ID).
Flag: --dry-run (Telegramʼga yubormaydi), --all (yangi snapshot boʼlmasa ham hisobot).
"""
from __future__ import annotations

import argparse
import fcntl
import html
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "reels_insights.json"
GROUPS_FILE = ROOT / "data" / "reels_groups.json"
METRICS = "views,reach,saved,shares,total_interactions,ig_reels_avg_watch_time,ig_reels_video_view_total_time"
WINDOWS = (24, 72)
MAX_AGE_H = 14 * 24
NOISE_REACH = 300
CLOSE_RATIO = 0.10

log = logging.getLogger("reels_insights")


def graph(path: str, params: dict) -> dict:
    ver = os.environ.get("META_GRAPH_API_VERSION", "v25.0")
    params = {**params, "access_token": os.environ["META_PAGE_ACCESS_TOKEN"]}
    for attempt in range(3):
        try:
            r = requests.get(f"https://graph.facebook.com/{ver}/{path}", params=params, timeout=30)
            data = r.json()
        except (requests.RequestException, ValueError) as exc:
            err = type(exc).__name__
        else:
            if "error" not in data:
                return data
            err = data["error"].get("message", "unknown")
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Graph {path.split('/')[-1]}: {err}")


def list_reels() -> list[dict]:
    out, params = [], {"fields": "id,shortcode,timestamp,media_product_type,caption,permalink", "limit": 50}
    path = f"{os.environ['META_INSTAGRAM_USER_ID']}/media"
    now = datetime.now(timezone.utc)
    while True:
        data = graph(path, params)
        stop = False
        for m in data.get("data", []):
            ts = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
            age = (now - ts).total_seconds() / 3600
            if age > MAX_AGE_H:
                stop = True
                break
            if m.get("media_product_type") == "REELS":
                m["age_h"] = age
                out.append(m)
        after = data.get("paging", {}).get("cursors", {}).get("after")
        if stop or not after or not data.get("paging", {}).get("next"):
            return out
        params = {**params, "after": after}


def fetch_insights(media_id: str) -> dict:
    data = graph(f"{media_id}/insights", {"metric": METRICS})
    vals = {}
    for item in data.get("data", []):
        v = (item.get("values") or [{}])[0].get("value")
        if v is not None:  # yoʼq metrika 0 emas, nomaʼlum
            vals[item["name"]] = v
    return vals


def load_store() -> dict:
    if STORE.exists():
        store = json.loads(STORE.read_text(encoding="utf-8"))
    else:
        store = {}
    store.setdefault("media", {})
    store.setdefault("pending", [])
    return store


def save_store(store: dict) -> None:
    tmp = STORE.with_name(f"{STORE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def caption_key(caption: str) -> str:
    first = (caption or "").strip().split("\n", 1)[0]
    return re.sub(r"\s+", " ", first).strip().lower()


def load_manual_groups() -> list[dict]:
    if GROUPS_FILE.exists():
        return json.loads(GROUPS_FILE.read_text(encoding="utf-8")).get("groups", [])
    return []


def age_hours(rec: dict) -> float:
    ts = datetime.strptime(rec["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
    return (datetime.now(timezone.utc) - ts).total_seconds() / 3600


def common_window(recs: list[dict]) -> str | None:
    """Guruh aʼzolari bir xil oynada solishtiriladi: hammasida bor eng katta oyna."""
    for w in sorted((str(x) for x in WINDOWS), key=int, reverse=True):
        if sum(1 for r in recs if w in r.get("snapshots", {})) >= 2:
            return w
    return None


def pick_winner(members: list[dict]) -> tuple[str | None, str]:
    """members: [{label, avg_s, reach, ...}] -> (winner_label|None, sabab)."""
    rated = [m for m in members if m["snap"] and m["avg_s"] is not None and m["reach"] is not None]
    if len(rated) < 2:
        return None, "kamida 2 variantda bir xil oynadagi maʼlumot yoʼq"
    rated.sort(key=lambda m: m["avg_s"], reverse=True)
    best = rated[0]["avg_s"]

    def close(m: dict) -> bool:
        return m["avg_s"] == best or (best > 0 and (best - m["avg_s"]) / best < CLOSE_RATIO)

    near = [m for m in rated if close(m)]
    if len(near) > 1:
        top = max(near, key=lambda m: m["reach"])
        reason = "oʼrtacha koʼrish farqi &lt;10%, reach boʼyicha"
    else:
        top = rated[0]
        reason = "oʼrtacha koʼrish vaqti boʼyicha"
    if top["reach"] < NOISE_REACH:
        return None, f"shovqin: yetakchi reach {top['reach']} &lt; {NOISE_REACH}"
    return top["label"], reason


def build_groups(store: dict) -> list[dict]:
    media = store["media"]
    by_sc = {r["shortcode"]: mid for mid, r in media.items()}
    groups, used = [], set()
    for g in load_manual_groups():
        ids = [by_sc[sc] for sc in g.get("shortcodes", []) if sc in by_sc]
        if len(ids) >= 2:
            groups.append({"name": g.get("name") or ids[0], "ids": ids, "labels": g.get("labels", {})})
            used.update(ids)
    auto: dict[str, list[str]] = {}
    for mid, r in media.items():
        # eski (oyna tashqarisidagi) reels yangi testga qoʼshilmaydi
        if mid not in used and r.get("caption_key") and age_hours(r) <= MAX_AGE_H:
            auto.setdefault(r["caption_key"], []).append(mid)
    for ids in auto.values():
        ids.sort(key=lambda i: media[i]["timestamp"])
        # bir xil caption, lekin bir-biridan 4 kundan uzoq - alohida test
        chunk = [ids[0]]
        for prev, cur in zip(ids, ids[1:]):
            gap = (datetime.strptime(media[cur]["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                   - datetime.strptime(media[prev]["timestamp"], "%Y-%m-%dT%H:%M:%S%z")).total_seconds() / 3600
            if gap > 96:
                if len(chunk) >= 2:
                    groups.append({"name": media[chunk[0]]["caption_first"], "ids": chunk, "labels": {}})
                chunk = []
            chunk.append(cur)
        if len(chunk) >= 2:
            groups.append({"name": media[chunk[0]]["caption_first"], "ids": chunk, "labels": {}})
    return groups


def fmt_group(g: dict, media: dict) -> str:
    recs = sorted((media[i] for i in g["ids"]), key=lambda r: r["timestamp"])
    win = common_window(recs)
    members = []
    for r in recs:
        lab = g["labels"].get(r["shortcode"], r["shortcode"])
        s = r.get("snapshots", {}).get(win) if win else None
        if s:
            avg = s.get("ig_reels_avg_watch_time")
            members.append({"label": lab, "snap": f"{win}h", "avg_s": None if avg is None else avg / 1000,
                            "reach": s.get("reach"), "views": s.get("views"),
                            "saved": s.get("saved"), "shares": s.get("shares")})
        else:
            members.append({"label": lab, "snap": None, "avg_s": None, "reach": None, "age_h": age_hours(r)})
    winner, reason = pick_winner(members)

    def v(x):
        return "?" if x is None else x

    lines = [f"<b>{html.escape(g['name'][:80])}</b>"]
    for m in members:
        mark = " ✅" if m["label"] == winner else ""
        if m["snap"]:
            avg = "?" if m["avg_s"] is None else f"{m['avg_s']:.1f}s"
            lines.append(f"• {html.escape(m['label'])} ({m['snap']}): views {v(m['views'])}, reach {v(m['reach'])}, "
                         f"oʼrt. {avg}, saqlash {v(m['saved'])}, ulashish {v(m['shares'])}{mark}")
        else:
            lines.append(f"• {html.escape(m['label'])}: {win or '24'}h maʼlumoti hali yoʼq ({m['age_h']:.0f} soat)")
    lines.append(f"→ Gʼolib: {html.escape(winner)} ({reason})" if winner else f"→ Gʼolib yoʼq: {reason}")
    return "\n".join(lines)


def send_telegram(text: str) -> None:
    token = os.environ["BOT_TOKEN"]
    chat = os.environ.get("REELS_REPORT_CHAT_ID") or os.environ["OWNER_ID"]
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
                      timeout=30)
    if not r.ok:
        raise RuntimeError(f"Telegram sendMessage {r.status_code}: {r.json().get('description')}")


def chunks(blocks: list[str], limit: int = 3900) -> list[str]:
    """Guruh bloklari chegarasidan boʼladi, HTML teg oʼrtasidan kesilmaydi."""
    out, cur = [], ""
    for b in blocks:
        if cur and len(cur) + 2 + len(b) > limit:
            out.append(cur)
            cur = b
        else:
            cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        out.append(cur)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    lock = open(STORE.with_suffix(".lock"), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)  # parallel ishga tushish snapshotni yoʼqotmasin

    store = load_store()
    media = store["media"]
    pending = set(store["pending"])
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    failed = 0
    for m in list_reels():
        rec = media.setdefault(m["id"], {"shortcode": m["shortcode"], "timestamp": m["timestamp"], "snapshots": {}})
        rec["caption_key"] = caption_key(m.get("caption", ""))
        rec["caption_first"] = (m.get("caption") or "").strip().split("\n", 1)[0]
        reached = [w for w in WINDOWS if m["age_h"] >= w]
        # 24h oynasi oʼtib ketgan boʼlsa, uni hozirgi (72h+) raqam bilan toʼldirmaymiz - notoʼgʼri boʼladi
        if reached and str(reached[-1]) not in rec["snapshots"]:
            w = reached[-1]
            try:
                vals = fetch_insights(m["id"])
            except RuntimeError as exc:
                failed += 1
                log.warning("insights %s: %s", m["shortcode"], exc)
                continue
            vals["fetched_at"] = now_iso
            rec["snapshots"][str(w)] = vals
            pending.add(m["id"])
            log.info("snapshot %s %sh views=%s", m["shortcode"], w, vals.get("views"))
    store["pending"] = sorted(pending)
    save_store(store)

    groups = [g for g in build_groups(store) if args.all or pending.intersection(g["ids"])]
    if not groups:
        log.info("yangi snapshot yoʼq, hisobot yuborilmaydi")
        return 1 if failed else 0
    blocks = ["<b>Trial reels hisobot</b>"] + [fmt_group(g, media) for g in groups]
    blocks.append(html.escape(f"Qoida: oʼrt. koʼrish vaqti; farq <10% boʼlsa reach; reach <{NOISE_REACH} - shovqin."))
    if failed:
        blocks.append(f"Diqqat: {failed} ta reel insights olinmadi, keyingi ishga tushishda qayta urinadi.")
    if args.dry_run:
        print("\n\n".join(blocks))
        return 0
    for part in chunks(blocks):
        send_telegram(part)
    store["pending"] = []  # faqat yuborilgandan keyin tozalanadi
    save_store(store)
    log.info("hisobot yuborildi: %d guruh", len(groups))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
