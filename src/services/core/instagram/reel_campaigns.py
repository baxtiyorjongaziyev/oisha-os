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
from src.services.core.instagram.lead_qualifier import QUESTION_MARKERS, _to_latin

logger = structlog.get_logger("InstagramReelCampaigns")

_SHORTCODE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/([\w-]+)")
_WORD = re.compile(r"(?:\w|[‘’\u0027])+")
_MAX_DETAILS_CHARS = 60
_claimed: set[str] = set()


@dataclass(frozen=True)
class ReelCampaign:
    code: str
    first_words: frozenset[str]  # izoh shu soʻz bilan boshlansa
    exact_words: frozenset[str]  # izoh faqat shu soʻzdan iborat boʻlsa
    dm_text: str
    public_ack: str
    facts: str = ""  # shu reeldagi oddiy savollar uchun AI konteksti
    details_dm: str = ""  # kalit soʻzdan keyin maʼlumot boʻlsa; {details} = oʻsha matn
    details_ack: str = ""
    min_detail_words: int = 1
    dm_failed_ack: str = ""  # boʻsh boʻlsa, DM ketmaganda ochiq javob yozilmaydi
    manual_rest: bool = False  # savol va kalit soʻzsiz koʻp soʻzli izoh AI ga emas, odamga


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


# Reellari hali chiqmagan: shortcode yoʻq, shuning uchun hech qaysi postda ishlamaydi.
# Yoqish: reel chiqqach REEL_CAMPAIGNS ga bitta qator qoʻshing, masalan
#     REEL_CAMPAIGNS["<reel shortcode>"] = PENDING_CAMPAIGNS["SJ-02"]
PENDING_CAMPAIGNS: Dict[str, ReelCampaign] = {
    "SJ-02": ReelCampaign(
        code="SJ-02",
        first_words=frozenset({"brand", "бранд", "brend", "бренд"}),
        exact_words=frozenset(),
        dm_text=(
            "Assalomu alaykum! Brend nomini tekshirish haqidagi video ostiga yozgan "
            "izohingiz boʻyicha yozyapman.\n\n"
            "Expert tekshiruv uchun shularni yuboring:\n\n"
            "1. Brend nomi. Qanday yozilishi aniq boʻlsin: lotinchami yoki kirillchami.\n"
            "2. Faoliyat turi. Nima sotasiz yoki qanday xizmat koʻrsatasiz?\n"
            "3. Logotip, agar tayyor boʻlsa. Boʻlmasa, nomning oʻzi yetarli."
        ),
        public_ack="Rahmat, Directʼga yozdim. Nom va faoliyat turini oʻsha yerda yuboring.",
        details_dm=(
            "Assalomu alaykum! Izohingizda shunday yozibsiz: «{details}».\n\n"
            "Expert tekshiruvdan oldin ikki narsani tasdiqlang:\n\n"
            "1. Brend nomi aynan qanday yoziladi, lotinchami yoki kirillchami? "
            "Bir harf farq qilsa ham, natija oʻzgarishi mumkin.\n"
            "2. Faoliyat turi aniq nima?\n\n"
            "Logotip tayyor boʻlsa, rasmini ham yuboring. Boʻlmasa, nomning oʻzi yetarli."
        ),
        details_ack="Rahmat, yozganingizni oldim. Aniqlashtirish uchun Directʼga yozdim.",
        dm_failed_ack="Rahmat. Expert tekshiruv uchun nom va faoliyat turini Directʼga yozing.",
        manual_rest=True,
    ),
    "SJ-03": ReelCampaign(
        code="SJ-03",
        first_words=frozenset({"brand", "бранд"}),
        exact_words=frozenset({"brend", "бренд"}),
        dm_text=(
            "Assalomu alaykum! Patent tezligi haqidagi videoga «BRAND» deb yozgan ekansiz.\n\n"
            "Expert tekshiruvni boshlash uchun brend nomi va sohangizni yozib yuboring. "
            "Masalan: BONNA, shirinliklar."
        ),
        public_ack="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
        details_dm=(
            "Assalomu alaykum! Izohingizda «{details}» deb yozibsiz.\n\n"
            "Expert tekshiruv uchun shu brend nomi va sohani olamiz. "
            "Toʻgʻrimi yoki tuzatish bormi?"
        ),
        details_ack="Rahmat! Directʼga yozdim, oʻsha yerda davom ettiramiz.",
        min_detail_words=2,
        dm_failed_ack="Rahmat, izohingizni koʻrdim. Menga Directʼda yozing, oʻsha yerda davom ettiramiz.",
        manual_rest=True,
    ),
}


def campaign_for_permalink(permalink: Optional[str]) -> Optional[ReelCampaign]:
    match = _SHORTCODE.search(permalink or "")
    return REEL_CAMPAIGNS.get(match.group(1)) if match else None


def _words(text: Optional[str]) -> list[str]:
    return [w for w in (m.strip("‘’\u0027") for m in _WORD.findall((text or "").lower())) if w]


def matches_keyword(campaign: ReelCampaign, comment_text: Optional[str]) -> bool:
    words = _words(comment_text)
    if not words:
        return False
    return words[0] in campaign.first_words or (len(words) == 1 and words[0] in campaign.exact_words)


def _is_question(text: str) -> bool:
    words = [_to_latin(w) for w in _words(text)]
    return "?" in text or any(w in QUESTION_MARKERS or w.startswith("narx") for w in words)


def plan_reply(campaign: ReelCampaign, comment_text: Optional[str]) -> Optional[tuple[str, str]]:
    """(DM, ochiq javob). ("", "") odam javob beradi. None: oddiy oqim davom etadi."""
    text = comment_text or ""
    keyword = matches_keyword(campaign, text)
    if campaign.manual_rest and (_is_question(text) or (not keyword and len(_words(text)) > 1)):
        return "", ""
    if not keyword:
        return None
    if campaign.details_dm:
        from src.services.core.instagram.webhook_processor import is_safe_public_reply
        details = " ".join(text[_WORD.search(text).end():].split()).strip(" -–—:;,.!+«»\"()")
        if (
            len(_words(details)) >= campaign.min_detail_words
            and len(details) <= _MAX_DETAILS_CHARS
            and is_safe_public_reply(details)  # havola, @nom va telefon qaytarilmaydi
        ):
            return campaign.details_dm.replace("{details}", details), campaign.details_ack
    return campaign.dm_text, campaign.public_ack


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
    "sent" DM ketdi, "failed" DM ketmadi, "held" mijozga hech narsa yuborilmadi.
    """
    plan = plan_reply(campaign, comment_text) if campaign else None
    if campaign is None or plan is None:
        return None
    dm_text, ack = plan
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
    sent = bool(dm_text) and await asyncio.to_thread(send_ig_private_reply, comment_id, dm_text, access_token)
    if sent:
        outcome = dm_text
    elif dm_text:
        outcome, ack = "DM YUBORILMADI. Izohga qoʻlda javob bering.", campaign.dm_failed_ack
    else:
        outcome = "AVTOJAVOB YOʻQ. Izohga qoʻlda javob bering."
    if ack:
        await asyncio.to_thread(reply_to_comment, comment_id, ack, access_token)
    await asyncio.to_thread(
        notify_crm, f"Instagram {campaign.code}", commenter_name, commenter_id, comment_text, outcome,
    )
    if not dm_text:
        return "held"
    return "sent" if sent else "failed"


async def campaign_for_media(media_id: str, comment_text: str, access_token: str) -> Optional[ReelCampaign]:
    """Webhook uchun: permalink faqat izoh biror qoidaga mos kelsa soʻraladi.

    Permalink olinmasa LookupError: izoh qaysi reelga tegishli ekani nomaʼlum.
    """
    if not media_id or not any(plan_reply(c, comment_text) for c in REEL_CAMPAIGNS.values()):
        return None
    try:
        resp = await asyncio.to_thread(
            requests.get, f"{graph_base()}/{media_id}",
            params={"fields": "permalink", "access_token": access_token}, timeout=10,
        )
        if resp.status_code == 200:
            campaign = campaign_for_permalink(resp.json().get("permalink"))
            return campaign if campaign and plan_reply(campaign, comment_text) else None
        reason = f"HTTP {resp.status_code}"
    except (requests.RequestException, ValueError) as exc:
        reason = type(exc).__name__  # exc matnida token boʻlishi mumkin
    raise LookupError(reason)
