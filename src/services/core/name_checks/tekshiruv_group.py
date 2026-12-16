"""“Umumiy tekshiruv” guruhidagi nom soʻrovlari (faqat oʻqish).

Sotuvchilar nomni asosan shu guruhning “Umumiy tekshiruv” boʻlimiga yozadi: baʼzan
`#tekshiruv Nom`, koʻpincha esa nom, faoliyat va @hasan_yahyo bilan, goh bitta, goh ikki
xabarda. Oisha buni oʻzi taniydi:

- soʻrov: jamoa aʼzosining (Hasanboydan boshqa) `#tekshiruv` yoki Hasanboy belgilangan xabari;
- ikki xabarga boʻlingan soʻrov (bir kishining oʻz xabariga reply qilgan davomi) bitta soʻrov;
- nom: `#tekshiruv` dan keyingi soʻz, “Nom:” qatori, boʻlmasa birinchi mazmunli qator;
- javob berilgan: Hasanboy soʻrovning istalgan xabariga (yoki unga reply qilingan xabarga) reply qilgan.
"""
from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set

from src.services.core.name_checks.models import GENERAL, NameCheck, fold, request_name

logger = logging.getLogger("NameCheckTekshiruvGroup")

TEKSHIRUV_GROUP_ID = -1002450888212
_INTERNAL = "2450888212"
GENERAL_TOPIC_ID = 870
EXPERT_TOPIC_ID = 872
_TOPIC_IDS = {1, GENERAL_TOPIC_ID, EXPERT_TOPIC_ID}
LOOKBACK_DAYS = 14
HISTORY_LIMIT = 600
SPLIT_WINDOW_MINUTES = 15
_MAX_HOPS = 4
UNNAMED = "nomi yozilmagan"

_TAG_RE = re.compile(r"#tekshiruv\b", re.IGNORECASE)
_NAME_LINE_RE = re.compile(r"^\W*(?:brend\s+)?(?:nom|nomi|название|номи|ном)\s*[:\-—]\s*(?P<v>.+)$", re.IGNORECASE)
_SKIP_LINE_RE = re.compile(
    r"^\W*(assal|ассал|salom|салом|faoliyat|фаолият|ekspert|эксперт|hasan\s+aka|хасан\s+ака)",
    re.IGNORECASE,
)
_MENTION_RE = re.compile(r"@\w+")


def link(message_id: int) -> str:
    return f"https://t.me/c/{_INTERNAL}/{int(message_id)}"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _text(msg: Any) -> str:
    return getattr(msg, "message", "") or ""


def reply_id(msg: Any) -> Optional[int]:
    """Haqiqiy reply raqami. Boʻlimning (topic) oʻziga “reply” hisoblanmaydi."""
    reply = getattr(msg, "reply_to", None)
    rid = getattr(reply, "reply_to_msg_id", None) if reply else None
    if not rid or int(rid) in _TOPIC_IDS:
        return None
    return int(rid)


def hasan_mention() -> str:
    try:
        from src.services.core.crm.team_roster import find_staff

        member = find_staff("hasanboy")
        if member and member.tg_username:
            return member.tg_username.lstrip("@").lower()
    except Exception:
        logger.debug("[TEKSHIRUV_GROUP] roster unavailable", exc_info=True)
    return "hasan_yahyo"


def is_request(msg: Any, staff: Set[int], hasan_id: Optional[int], mention: str) -> bool:
    sender = getattr(msg, "sender_id", None)
    if sender not in staff or sender == hasan_id:
        return False
    text = _text(msg)
    return bool(_TAG_RE.search(text)) or f"@{mention}" in text.casefold()


def tagged_name(text: str) -> Optional[str]:
    """`#tekshiruv Nom` yoki “Nom: …” qatoridagi nom."""
    name = request_name(text) if _TAG_RE.search(text or "") else None
    if name and name.casefold() != "nom":
        return name
    for line in (text or "").splitlines():
        match = _NAME_LINE_RE.match(line.strip())
        if match:
            return _MENTION_RE.sub("", match.group("v")).strip()[:80] or None
    return None


def first_line(text: str) -> Optional[str]:
    for line in (text or "").splitlines():
        line = _MENTION_RE.sub("", line).strip(" \t.,:;-—")
        if line and not _SKIP_LINE_RE.match(line) and not _TAG_RE.search(line):
            return line[:80]
    return None


def _same_split(msg: Any, parent: Any) -> bool:
    if parent is None or getattr(parent, "sender_id", None) != getattr(msg, "sender_id", None):
        return False
    gap = _aware(msg.date) - _aware(parent.date)
    return timedelta(0) <= gap <= timedelta(minutes=SPLIT_WINDOW_MINUTES)


def build_requests(
    messages: Iterable[Any], staff: Set[int], hasan_id: Optional[int], mention: str,
) -> List[Dict[str, Any]]:
    """Xabarlardan soʻrovlar: {anchor, members, name, msg}. Boʻlingan xabarlar birlashtiriladi."""
    by_id = {int(m.id): m for m in messages}
    requests: Dict[int, Dict[str, Any]] = {}
    member_of: Dict[int, int] = {}
    for msg in sorted(by_id.values(), key=lambda m: m.id):
        parent = by_id.get(reply_id(msg) or 0)
        split = _same_split(msg, parent)
        sender = getattr(msg, "sender_id", None)
        # davomi: oldingi soʻrovga qoʻshiladi (hashtag yoki belgisiz boʻlsa ham)
        continues = split and parent.id in member_of and sender in staff and sender != hasan_id
        if not continues and not is_request(msg, staff, hasan_id, mention):
            continue
        if continues:
            req = requests[member_of[parent.id]]
            req["members"].add(msg.id)
            member_of[msg.id] = req["anchor"]
            req["name"] = req["name"] or tagged_name(_text(msg)) or first_line(_text(msg))
            continue
        name = tagged_name(_text(msg))
        if not name and split:
            name = tagged_name(_text(parent)) or first_line(_text(parent))
        name = name or first_line(_text(msg))
        if not name and parent is not None:
            name = first_line(_text(parent))
        anchor = parent.id if split else msg.id
        members = {msg.id, anchor}
        requests[anchor] = {"anchor": anchor, "members": members, "name": name, "msg": msg}
        for mid in members:
            member_of[mid] = anchor
    return list(requests.values())


def answered_anchors(messages: Iterable[Any], requests: List[Dict[str, Any]], hasan_id: Optional[int]) -> Set[int]:
    """Hasanboy reply qilgan soʻrovlar (reply zanjiri orqali ham)."""
    by_id = {int(m.id): m for m in messages}
    member_of = {mid: r["anchor"] for r in requests for mid in r["members"]}
    answered: Set[int] = set()
    for msg in by_id.values():
        if getattr(msg, "sender_id", None) != hasan_id:
            continue
        rid = reply_id(msg)
        for _ in range(_MAX_HOPS):
            if rid is None:
                break
            if rid in member_of:
                answered.add(member_of[rid])
                break
            parent = by_id.get(rid)
            rid = reply_id(parent) if parent is not None else None
    return answered


async def group_pending(client: Any, hasan_id: Optional[int], now: datetime, done: Dict[str, Any]) -> List[NameCheck]:
    """“Umumiy tekshiruv” guruhidagi javob kutayotgan soʻrovlar."""
    from src.services.core.name_checks.collector import _sender_label, _staff_ids

    since = _aware(now) - timedelta(days=LOOKBACK_DAYS)
    messages = []
    async for msg in client.iter_messages(TEKSHIRUV_GROUP_ID, limit=HISTORY_LIMIT):
        if _aware(msg.date) < since:
            break
        messages.append(msg)
    requests = build_requests(messages, _staff_ids(hasan_id or 0), hasan_id, hasan_mention())
    answered = answered_anchors(messages, requests, hasan_id)
    items = []
    for req in requests:
        key = f"treq:{req['anchor']}"
        if req["anchor"] in answered or key in done:
            continue
        msg = req["msg"]
        items.append(NameCheck(
            key, GENERAL, req["name"] or UNNAMED,
            _sender_label(getattr(msg, "sender_id", None), ""), _aware(msg.date), link(req["anchor"]),
        ))
    return items


def merge_unique(*lists: Iterable[NameCheck]) -> List[NameCheck]:
    """Bir xil nom ikki guruhda boʻlsa, eng eskisi qoladi.

    Tashlangan nusxaning kaliti qolganiga `|` bilan qoʻshiladi, shunda Hasanboy raqamini
    yozib “bajarildi” desa ikkalasi ham belgilanadi (`digest.mark_done` boʻlib saqlaydi).
    """
    best: Dict[str, NameCheck] = {}
    for item in sorted((i for lst in lists for i in lst), key=lambda i: i.since):
        same = item.key if item.name == UNNAMED else f"{item.kind}:{fold(item.name)}"
        kept = best.get(same)
        best[same] = replace(kept, key=f"{kept.key}|{item.key}") if kept else item
    return list(best.values())
