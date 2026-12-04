"""Bitta reelga bogʻlangan kalit soʻz qoidalari: izoh -> DM -> ochiq javob.

Qoida reelning permalink kodi (shortcode) boʻyicha topiladi, shuning uchun
boshqa videolardagi izohlarga taʼsir qilmaydi. Har izohga DM koʻpi bilan bir
marta uriniladi: holat yuborishdan OLDIN bazaga yoziladi.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests
import structlog

from src.services.core.instagram.graph_version import graph_base

logger = structlog.get_logger("InstagramReelCampaigns")

_SHORTCODE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/([\w-]+)")
_claimed: set[str] = set()


@dataclass(frozen=True)
class ReelCampaign:
    code: str
    first_words: frozenset[str]  # izoh shu soʻz bilan boshlansa
    exact_words: frozenset[str]  # izoh faqat shu soʻzdan iborat boʻlsa
    dm_text: str
    public_ack: str
    facts: str  # shu reeldagi oddiy savollar uchun AI konteksti


REEL_CAMPAIGNS: Dict[str, ReelCampaign] = {
    "DgYJeqgtWXb": ReelCampaign(
        code="SJ-01",
        first_words=frozenset({"brand", "бранд"}),
        exact_words=frozenset({"brend", "бренд"}),
        dm_text=(
            "Assalomu alaykum! Firma ochmasdan brendni patentlash haqidagi video ostida "
            "«BRAND» deb yozgan ekansiz.\n\n"
            "Qisqasi: brendni YTT yoki MChJ ochmasdan, oʻz nomingizga roʻyxatdan oʻtkazish "
            "mumkin. Keyin firma ochsangiz, qayta patentlash shart emas.\n\n"
            "Sizda brend nomi tanlanganmi yoki hali oʻylayapsizmi?"
        ),
        public_ack="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
        facts=(
            "Video faktlari: brendni YTT yoki MChJ ochmasdan, jismoniy shaxs sifatida oʻz "
            "nomiga roʻyxatdan oʻtkazish mumkin. Keyin firma ochilsa, qayta patentlash shart "
            "emas; zarur boʻlsa, firmaga foydalanish huquqi alohida hujjat bilan beriladi. "
            "Faktlarda yoʻq huquqiy savolga taxmin bilan javob berma: aniqlashtirish "
            "kerakligini ayt."
        ),
    ),
}


def campaign_for_permalink(permalink: Optional[str]) -> Optional[ReelCampaign]:
    match = _SHORTCODE.search(permalink or "")
    return REEL_CAMPAIGNS.get(match.group(1)) if match else None


def matches_keyword(campaign: ReelCampaign, comment_text: Optional[str]) -> bool:
    words = re.findall(r"\w+", (comment_text or "").lower())
    if not words:
        return False
    return words[0] in campaign.first_words or (len(words) == 1 and words[0] in campaign.exact_words)


def with_facts(campaign: Optional[ReelCampaign], caption: str) -> str:
    """AI uchun post matniga tasdiqlangan faktlarni qoʻshadi."""
    return f"{campaign.facts}\n\n{caption}".strip() if campaign else caption


def _resolve_db(db: Optional[Any]) -> Optional[Any]:
    if db is not None:
        return db
    try:
        from src.api.routes.state import api_state
        return api_state.db_instance
    except Exception:  # noqa: BLE001
        return None


async def _claim(db: Any, comment_id: str, campaign: ReelCampaign) -> bool:
    """False: bu izoh allaqachon olingan. Xotira belgisi parallel oqimlarni toʻsadi."""
    if comment_id in _claimed:
        return False
    _claimed.add(comment_id)
    key = f"ig_reel_campaign:{comment_id}"
    try:
        if await db.get_state(key):
            return False
        await db.set_state(key, campaign.code)
    except Exception:
        _claimed.discard(comment_id)
        raise
    return True


async def handle_reel_keyword(
    campaign: Optional[ReelCampaign], *, comment_id: str, comment_text: str,
    commenter_id: str, commenter_name: str, access_token: str, db: Optional[Any],
) -> Optional[str]:
    """None: qoidaga tegishli emas. Aks holda AI javobi yozilmaydi:
    "sent" DM ketdi, "failed" DM ketmadi, "held" hozir hech narsa yuborilmadi.
    """
    if campaign is None or not matches_keyword(campaign, comment_text):
        return None
    db = _resolve_db(db)
    if db is None:
        logger.warning("[META] Reel campaign skipped: no database", comment_id=comment_id)
        return "held"
    try:
        if not await _claim(db, comment_id, campaign):
            return "held"
    except Exception as exc:  # noqa: BLE001 - holat saqlanmasa yubormaymiz, keyingi aylanishda qayta uriniladi
        logger.error("[META] Reel campaign state failed", comment_id=comment_id, error=str(exc))
        return "held"

    from src.services.core.instagram_agent import notify_crm, reply_to_comment, send_ig_private_reply
    sent = await asyncio.to_thread(send_ig_private_reply, comment_id, campaign.dm_text, access_token)
    if sent:
        await asyncio.to_thread(reply_to_comment, comment_id, campaign.public_ack, access_token)
        outcome = campaign.dm_text
    else:
        outcome = "DM YUBORILMADI. Izohga qoʻlda javob bering."
    await asyncio.to_thread(
        notify_crm, f"Instagram {campaign.code}", commenter_name, commenter_id, comment_text, outcome,
    )
    return "sent" if sent else "failed"


async def campaign_for_media(media_id: str, comment_text: str, access_token: str) -> Optional[ReelCampaign]:
    """Webhook uchun: permalink faqat izoh biror kalit soʻzga mos kelsa soʻraladi."""
    if not media_id or not any(matches_keyword(c, comment_text) for c in REEL_CAMPAIGNS.values()):
        return None
    try:
        resp = await asyncio.to_thread(
            requests.get, f"{graph_base()}/{media_id}",
            params={"fields": "permalink", "access_token": access_token}, timeout=10,
        )
        if resp.status_code == 200:
            return campaign_for_permalink(resp.json().get("permalink"))
        logger.warning("[META] Permalink fetch failed", status_code=resp.status_code)
    except (requests.RequestException, ValueError) as exc:
        logger.warning("[META] Permalink fetch failed", error=type(exc).__name__)
    return None
