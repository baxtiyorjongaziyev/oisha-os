#!/usr/bin/env python3
"""Instagram Trial reels insights: 24h/72h snapshot + A/B/C g'olib tavsiyasi.

Har kuni systemd timer (oisha-reels-insights.timer) ishga tushiradi.
1. /{ig_user}/media dan reels ro'yxati.
2. 24 va 72 soatdan oshgan reelsga bir martalik snapshot:
   views, reach, saved, shares, total_interactions,
   ig_reels_avg_watch_time, ig_reels_video_view_total_time.
3. Bir rubrikaning variantlari (caption birinchi qatori bir xil, yoki
   data/reels_groups.json dagi shortcode ro'yxati) guruhlanadi:
   - avg watch time bo'yicha;
   - farq <10% bo'lsa reach bo'yicha;
   - g'olib reach <300 bo'lsa - shovqin, g'olib yo'q.
4. Owner'ga Telegram hisobot (BOT_TOKEN -> OWNER_ID).

Saqlash: data/reels_insights.json. Token hech qayerga yozilmaydi.
Env: META_PAGE_ACCESS_TOKEN, META_INSTAGRAM_USER_ID, META_GRAPH_API_VERSION,
     BOT_TOKEN, OWNER_ID (yoki REELS_REPORT_CHAT_ID).
Flag: --dry-run (Telegram'ga yubormaydi), --all (yangi snapshot bo'lmasa ham hisobot).
"""
from __future__ import annotations

import argparse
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
        v = item.get("values") or [{}]
        vals[item["name"]] = v[0].get("value", 0)
    return vals


def load_store() -> dict:
    if STORE.exists():
        return json.loads(STORE.read_text(encoding="utf-8"))
    return {"media": {}}


def save_store(store: dict) -> None:
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def caption_key(caption: str) -> str:
    first = (caption or "").strip().split("\n", 1)[0]
    return re.sub(r"\s+", " ", first).strip().lower()[:120]


def load_manual_groups() -> list[dict]:
    if GROUPS_FILE.exists():
        return json.loads(GROUPS_FILE.read_text(encoding="utf-8")).get("groups", [])
    return []


def latest(rec: dict) -> tuple[str, dict] | None:
    snaps = rec.get("snapshots", {})
    for w in sorted(snaps, key=int, reverse=True):
        return f"{w}h", snaps[w]
    return None


def pick_winner(members: list[dict]) -> tuple[str | None, str]:
    """members: [{label, avg_s, reach, ...}] -> (winner_label|None, sabab)."""
    rated = [m for m in members if m["snap"]]
    if len(rated) < 2:
        return None, "kamida 2 variantda 24 soatlik ma'lumot yo'q"
    rated.sort(key=lambda m: m["avg_s"], reverse=True)
    top, second = rated[0], rated[1]
    if top["avg_s"] > 0 and (top["avg_s"] - second["avg_s"]) / top["avg_s"] < CLOSE_RATIO:
        close = [m for m in rated if top["avg_s"] > 0 and (top["avg_s"] - m["avg_s"]) / top["avg_s"] < CLOSE_RATIO]
        top = max(close, key=lambda m: m["reach"])
        reason = "o'rtacha ko'rish farqi &lt;10%, reach bo'yicha"
    else:
        reason = "o'rtacha ko'rish vaqti bo'yicha"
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
        if mid not in used and r.get("caption_key"):
            auto.setdefault(r["caption_key"], []).append(mid)
    for key, ids in auto.items():
        if len(ids) >= 2:
            groups.append({"name": media[ids[0]]["caption_first"], "ids": ids, "labels": {}})
    return groups


def fmt_group(g: dict, media: dict) -> str:
    members = []
    for mid in sorted(g["ids"], key=lambda i: media[i]["timestamp"]):
        r = media[mid]
        lab = g["labels"].get(r["shortcode"], r["shortcode"])
        snap = latest(r)
        if snap:
            w, s = snap
            avg_s = (s.get("ig_reels_avg_watch_time") or 0) / 1000
            members.append({"label": lab, "snap": w, "avg_s": avg_s, "reach": s.get("reach", 0), "views": s.get("views", 0),
                            "saved": s.get("saved", 0), "shares": s.get("shares", 0)})
        else:
            members.append({"label": lab, "snap": None, "avg_s": 0, "reach": 0, "views": 0, "saved": 0, "shares": 0,
                            "age_h": r.get("age_h", 0)})
    winner, reason = pick_winner(members)
    lines = [f"<b>{html.escape(g['name'][:80])}</b>"]
    for m in members:
        mark = " ✅" if m["label"] == winner else ""
        if m["snap"]:
            lines.append(f"• {html.escape(m['label'])} ({m['snap']}): views {m['views']}, reach {m['reach']}, "
                         f"o'rt. {m['avg_s']:.1f}s, saqlash {m['saved']}, ulashish {m['shares']}{mark}")
        else:
            lines.append(f"• {html.escape(m['label'])}: hali 24 soat bo'lmadi ({m['age_h']:.0f} soat)")
    lines.append(f"→ G'olib: {html.escape(winner)} ({reason})" if winner else f"→ G'olib yo'q: {reason}")
    return "\n".join(lines)


def send_telegram(text: str) -> None:
    token = os.environ["BOT_TOKEN"]
    chat = os.environ.get("REELS_REPORT_CHAT_ID") or os.environ["OWNER_ID"]
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
                      timeout=30)
    if not r.ok:
        raise RuntimeError(f"Telegram sendMessage {r.status_code}: {r.json().get('description')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    store = load_store()
    media = store["media"]
    touched: set[str] = set()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for m in list_reels():
        rec = media.setdefault(m["id"], {"shortcode": m["shortcode"], "timestamp": m["timestamp"], "snapshots": {}})
        rec["caption_key"] = caption_key(m.get("caption", ""))
        rec["caption_first"] = (m.get("caption") or "").strip().split("\n", 1)[0]
        rec["age_h"] = round(m["age_h"], 1)
        reached = [w for w in WINDOWS if m["age_h"] >= w]
        if reached and str(reached[-1]) not in rec["snapshots"]:
            w = reached[-1]  # eng katta o'tilgan oyna; o'tkazib yuborilgan kichigi qayta tiklanmaydi
            vals = fetch_insights(m["id"])
            vals["fetched_at"] = now_iso
            rec["snapshots"][str(w)] = vals
            touched.add(m["id"])
            log.info("snapshot %s %sh views=%s", m["shortcode"], w, vals.get("views"))
    save_store(store)

    groups = [g for g in build_groups(store)
              if args.all or touched.intersection(g["ids"])]
    if not groups:
        log.info("yangi snapshot yo'q, hisobot yuborilmaydi")
        return 0
    text = "<b>Trial reels hisobot</b>\n\n" + "\n\n".join(fmt_group(g, media) for g in groups)
    text += "\n\n" + html.escape(f"Qoida: o'rt. ko'rish vaqti; farq <10% bo'lsa reach; reach <{NOISE_REACH} - shovqin.")
    if args.dry_run:
        print(text)
    else:
        for i in range(0, len(text), 3900):
            send_telegram(text[i:i + 3900])
        log.info("hisobot yuborildi: %d guruh", len(groups))
    return 0


if __name__ == "__main__":
    sys.exit(main())
