"""Keyword DM automation for specific Instagram videos.

Off by default. Enable per video with the post's shortcode:
    IG_VIDEO_AUTOMATIONS="SJ-01=<shortcode>,SJ-02=<shortcode>"
"""
from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
import structlog

from src.services.core.instagram.graph_version import graph_base
from src.services.core.instagram.lead_qualifier import QUESTION_MARKERS, _to_latin

logger = structlog.get_logger("InstagramVideoAutomations")

_CLAIM_DIR = Path(__file__).resolve().parents[4] / "data" / "ig_video_claims"
_WORD = re.compile(r"(?:\w|[`‘’ʻʼ'])+")
_MAX_QUOTE_CHARS = 60
_shortcode_cache: dict[str, str] = {}


@dataclass(frozen=True)
class VideoRule:
    dm: str
    ack: str
    dm_with_details: str = ""  # {details} = comment text after the keyword
    ack_with_details: str = ""
    dm_failed_ack: str = ""  # empty = stay silent, the team is notified anyway
    min_detail_words: int = 1
    brend_prefix: bool = False  # "brend ATLAS kofe" also counts, not only "brand ..."


VIDEO_RULES: dict[str, VideoRule] = {
    "SJ-01": VideoRule(
        dm=(
            "Assalomu alaykum! Firma ochmasdan brendni patentlash haqidagi video ostida "
            "«BRAND» deb yozgan ekansiz.\n\n"
            "Qisqasi: brendni YTT yoki MChJ ochmasdan, oʻz nomingizga roʻyxatdan oʻtkazish "
            "mumkin. Keyin firma ochsangiz, qayta patentlash shart emas.\n\n"
            "Sizda brend nomi tanlanganmi yoki hali oʻylayapsizmi?"
        ),
        ack="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
    ),
    "SJ-02": VideoRule(
        dm=(
            "Assalomu alaykum! Brend nomini tekshirish haqidagi video ostiga yozgan "
            "izohingiz boʻyicha yozyapman.\n\n"
            "Expert tekshiruv uchun shularni yuboring:\n\n"
            "1. Brend nomi. Qanday yozilishi aniq boʻlsin: lotinchami yoki kirillchami.\n"
            "2. Faoliyat turi. Nima sotasiz yoki qanday xizmat koʻrsatasiz?\n"
            "3. Logotip, agar tayyor boʻlsa. Boʻlmasa, nomning oʻzi yetarli."
        ),
        ack="Rahmat, Directʼga yozdim. Nom va faoliyat turini oʻsha yerda yuboring.",
        dm_with_details=(
            "Assalomu alaykum! Izohingizda shunday yozibsiz: «{details}».\n\n"
            "Expert tekshiruvdan oldin ikki narsani tasdiqlang:\n\n"
            "1. Brend nomi aynan qanday yoziladi, lotinchami yoki kirillchami? "
            "Bir harf farq qilsa ham, natija oʻzgarishi mumkin.\n"
            "2. Faoliyat turi aniq nima?\n\n"
            "Logotip tayyor boʻlsa, rasmini ham yuboring. Boʻlmasa, nomning oʻzi yetarli."
        ),
        ack_with_details="Rahmat, yozganingizni oldim. Aniqlashtirish uchun Directʼga yozdim.",
        dm_failed_ack="Rahmat. Expert tekshiruv uchun nom va faoliyat turini Directʼga yozing.",
        brend_prefix=True,
    ),
    "SJ-03": VideoRule(
        dm=(
            "Assalomu alaykum! Patent tezligi haqidagi videoga «BRAND» deb yozgan ekansiz.\n\n"
            "Expert tekshiruvni boshlash uchun brend nomi va sohangizni yozib yuboring. "
            "Masalan: BONNA, shirinliklar."
        ),
        ack="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
        dm_with_details=(
            "Assalomu alaykum! Izohingizda «{details}» deb yozibsiz.\n\n"
            "Expert tekshiruv uchun shu brend nomi va sohani olamiz. "
            "Toʻgʻrimi yoki tuzatish bormi?"
        ),
        ack_with_details="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
        dm_failed_ack="Rahmat, izohingizni koʻrdim. Menga Directʼda yozing, oʻsha yerda davom ettiramiz.",
        min_detail_words=2,
    ),
}


def _configured() -> dict[str, str]:
    """{shortcode: video key} from IG_VIDEO_AUTOMATIONS; unknown keys are ignored."""
    out: dict[str, str] = {}
    for pair in os.getenv("IG_VIDEO_AUTOMATIONS", "").split(","):
        key, _, code = pair.partition("=")
        if key.strip() in VIDEO_RULES and code.strip():
            out[code.strip()] = key.strip()
    return out


def video_for_permalink(permalink: str) -> Optional[str]:
    parts = (permalink or "").split("?")[0].rstrip("/").split("/")
    return _configured().get(parts[-1])


def _tokens(text: str) -> list[str]:
    return [t for t in (w.strip("'") for w in _WORD.findall(_to_latin((text or "").lower()))) if t]


def _is_question(text: str, tokens: list[str]) -> bool:
    return "?" in text or any(t in QUESTION_MARKERS or t.startswith("narx") for t in tokens)


def _is_keyword(rule: VideoRule, tokens: list[str]) -> bool:
    if not tokens:
        return False
    return tokens[0] == "brand" or (tokens[0] == "brend" and (rule.brend_prefix or len(tokens) == 1))


def plan_reply(video: str, text: str) -> tuple[str, str, str]:
    """(action, dm, public ack). Actions: "dm", "human" (team answers), "default" (old flow)."""
    from src.services.core.instagram.webhook_processor import is_safe_public_reply

    rule, tokens = VIDEO_RULES[video], _tokens(text)
    if not _is_keyword(rule, tokens) or _is_question(text, tokens):
        return ("human" if len(tokens) > 1 or "?" in text else "default"), "", ""

    first = _WORD.search(text)
    details = " ".join(text[first.end():].split()).strip(" -–—:;,.!+«»\"'()") if first else ""
    if (
        rule.dm_with_details
        and len(_tokens(details)) >= rule.min_detail_words
        and len(details) <= _MAX_QUOTE_CHARS
        and is_safe_public_reply(details)
    ):
        dm, ack = rule.dm_with_details.replace("{details}", details), rule.ack_with_details
    else:
        dm, ack = rule.dm, rule.ack
    return "dm", _ascii_apostrophes(dm), _ascii_apostrophes(ack)


def _ascii_apostrophes(text: str) -> str:
    """Owner-approved copy uses a plain apostrophe; source code may not (AGENTS.md rule 12)."""
    return text.replace("ʻ", "'").replace("ʼ", "'")


def _claim(comment_id: str) -> bool:
    """Atomically reserve a comment so webhook, backfill and restarts never DM twice."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", comment_id):
        raise ValueError("unexpected comment id")
    _CLAIM_DIR.mkdir(parents=True, exist_ok=True)
    try:
        (_CLAIM_DIR / comment_id).open("x").close()
        return True
    except FileExistsError:
        return False


async def handle_video_comment(
    video: str, comment_id: str, text: str, commenter_id: str, commenter_name: str,
    token: str, *, dry_run: bool = False,
) -> bool:
    """True if this comment is fully owned here and the old AI/keyword flow must not run."""
    from src.services.core import instagram_agent as agent

    action, dm, ack = plan_reply(video, text)
    if action == "default":
        return False
    if dry_run:
        logger.info("[IG-VIDEO] Would handle", video=video, action=action, comment_id=comment_id)
        return True
    try:
        if not _claim(comment_id):
            return True
    except (OSError, ValueError) as exc:
        # Without a durable claim a DM could repeat on every scan, so send nothing.
        logger.error("[IG-VIDEO] Claim failed, nothing sent", comment_id=comment_id, error=str(exc))
        return True

    if action == "human":
        status = "JAVOB KERAK"
    elif await asyncio.to_thread(agent.send_ig_private_reply, comment_id, dm, token):
        status = "DM yuborildi"
    else:
        status = "DM KETMADI, javob kerak"
        ack = _ascii_apostrophes(VIDEO_RULES[video].dm_failed_ack)
    if ack and not await asyncio.to_thread(agent.reply_to_comment, comment_id, ack, token):
        status += ", ochiq javob chiqmadi"
    await asyncio.to_thread(
        agent.notify_crm, f"Instagram {video}: {status}", commenter_name, commenter_id, text, dm or "-",
    )
    return True


def _fetch_permalink(media_id: str, token: str) -> str:
    if media_id not in _shortcode_cache:
        try:
            resp = requests.get(
                f"{graph_base()}/{media_id}",
                params={"fields": "permalink", "access_token": token}, timeout=10,
            )
            permalink = resp.json().get("permalink", "") if resp.status_code == 200 else ""
        except (requests.RequestException, ValueError):
            permalink = ""
        if not permalink:
            logger.warning("[IG-VIDEO] Permalink lookup failed", media_id=media_id)
            return ""
        _shortcode_cache[media_id] = permalink
    return _shortcode_cache[media_id]


async def handle_webhook_comment(
    media_id: str, comment_id: str, text: str, commenter_id: str, commenter_name: str, token: str,
) -> bool:
    """Webhook entry. Deferred comments return True; the backfill loop answers them later."""
    from src.time_utils import get_local_now, is_quiet_hours

    if not media_id or not _configured():
        return False
    permalink = await asyncio.to_thread(_fetch_permalink, media_id, token)
    if not permalink:
        return _tokens(text)[:1] in (["brand"], ["brend"])
    video = video_for_permalink(permalink)
    if not video:
        return False
    if is_quiet_hours(get_local_now()):
        return plan_reply(video, text)[0] != "default"
    return await handle_video_comment(video, comment_id, text, commenter_id, commenter_name, token)
