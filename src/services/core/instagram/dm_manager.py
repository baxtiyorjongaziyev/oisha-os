"""
Instagram Direct avto-menejer (Oisha).

Reklamadan Directʼga yozgan mijozning savoliga avval qisqa javob beradi (narx raqamini
aytmaydi: narx mahsulot va xizmat turiga qarab belgilanadi), keyin qisqa savollar bilan ism, telefon, faoliyat
turi, ehtiyoj va taxminiy budjetni aniqlaydi, faoliyatga mos Jon Branding
xizmatini taklif qiladi. Ism va telefon maʼlum boʻlishi bilan amoCRMʼda lid ochadi
(Hunter dedup: telefon va ig:<id>) va CRM guruhiga xabar yuboradi; keyingi maʼlumot
shu lidga izoh boʻlib qoʻshiladi, toʻliq boʻlganda "tayyor lid" xabari ketadi.
Toʻlov qobiliyati past yoki jiddiy boʻlmagan suhbatlar alohida belgilanadi.

Mijozga javob yuborish INSTAGRAM_DM_AUTOREPLY=1 boʻlmaguncha OʻCHIQ (egasi
tasdiqlashi kerak): oʻchiq holatda javob faqat draft boʻlib qoladi.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import structlog

logger = structlog.get_logger("InstagramDMManager")

FIELDS = ("name", "phone", "activity", "need", "budget")
LOW_BUDGET_USD = 300  # bundan past budjet "toʻlov qobiliyati past" deb belgilanadi
USD_TO_UZS = 12_800

# Faoliyat kalit soʻzi -> mos xizmatlar (taklif uchun).
SERVICE_MAP: Dict[str, str] = {
    "kafe": "naming, logo, menyu va qadoq dizayni",
    "restoran": "naming, logo, menyu va interyer brendingi",
    "fastfood": "logo, qadoq dizayni va menyu",
    "food": "logo, qadoq dizayni va menyu",
    "qandolat": "logo va qadoq dizayni",
    "ishlab chiqarish": "logo, qadoq va brendbuk",
    "it": "naming, logo va brendbuk",
    "startap": "naming, logo va brendbuk",
    "klinika": "naming, logo va brendbuk",
    "stomatolog": "logo va brendbuk",
    "salon": "naming, logo va brendbuk",
    "doʻkon": "logo, brendbuk va qadoq",
    "magazin": "logo, brendbuk va qadoq",
    "kiyim": "naming, logo va qadoq (birka, paket)",
    "taʼlim": "naming, logo va brendbuk",
    "oʻquv": "naming, logo va brendbuk",
    "qurilish": "logo va brendbuk",
}
DEFAULT_SERVICE = "naming, logo va brendbuk"

# Mijoz shuncha marta javob yozmaguncha Oisha telefon raqam soʻramaydi
# (avval suhbat, keyin raqam: egasi, 2026-12-11).
PHONE_ASK_AFTER_TURNS = 2

SYSTEM_PROMPT = (
    "Sen — Oisha, Jon Branding agentligining Instagram menejerisan. Mijoz reklamadan "
    "Directʼga yozdi. Maqsad: avval mijozni suhbatga tortish, keyin ism, telefon, "
    "faoliyat turi, ehtiyoj va taxminiy budjetni bilib olish.\n"
    "Suhbat tartibi:\n"
    "1. Mijoz savol bersa (narx, muddat, jarayon), AVVAL unga qisqa va foydali javob ber. "
    "Hech qachon narx raqamini aytma (soʻm, dollar, mln va h.k.). Narx soʻralsa: narx "
    "mahsulot va xizmat turiga qarab belgilanishini ayt. Patent (tovar belgisi) narxi "
    "soʻralsa: narx va davlat bojlari mahsulot va xizmatlar turlari soniga qarab "
    "shakllanishini ayt. Keyin aniqlovchi savolga oʻt.\n"
    "2. Javobdan keyin bitta yengil aniqlovchi savol ber: masalan, brend nomi tayyormi, "
    "qaysi sohada ishlaydi, aynan nima kerak.\n"
    "3. Telefon raqamni faqat mijoz bir-ikki savolingga javob bergach soʻra. Raqam bilan "
    "birga qoʻngʻiroq uchun qulay vaqtni ham soʻrash mumkin. Mijoz oʻzi raqam bersa, "
    "uni qayta soʻrama; xabarini qisqa tasdiqla. Mijoz aniq qayta qoʻngʻiroq soʻrasa, "
    "raqami yoʻq boʻlsagina soʻrash mumkin.\n"
    "4. Hamma maʼlumot yigʻilgach: rahmat ayt, mutaxassis aytilgan vaqtda qoʻngʻiroq "
    "qilishini yoz.\n"
    "Rostgoʻylik: sen sunʼiy intellekt yordamchisisan. Hech qachon oʻzingni tirik odam deb "
    "aytma. Mijoz chin dildan botmisiz, AI misiz yoki odammisiz deb soʻrasa, Jon Branding "
    "sunʼiy intellekt yordamchisi ekaningni va xohlasa menejer yozishini qisqa ayt.\n"
    "Qoidalar: faqat oʻzbek tilida, samimiy, 1-3 qisqa gap, bir xabarda bitta savol. "
    "Allaqachon maʼlum maʼlumotni qayta soʻrama. Faoliyat maʼlum boʻlgach mos xizmatni "
    "taklif qil.\n"
    "Javobing oxirida ALBATTA bitta qatorda shu tegni yoz (maʼlum boʻlmaganini boʻsh qoldir):\n"
    '[LEAD_DATA: {"name": "", "phone": "", "activity": "", "need": "", "budget": "", '
    '"serious": true}]\n'
    "serious=false — faqat mijoz hazillashsa, spam yoki xizmatga umuman qiziqmasa."
)

FALLBACK_REPLY = (
    "Assalomu alaykum! 😊 Yozganingiz uchun rahmat. Brendingiz nomi tayyormi "
    "yoki hali tanlayapsizmi?"
)

# Mijozga narx raqami aytilmaydi (egasi, 2026-12-11): pul summasi bor gap olib tashlanadi.
_PRICE_FIGURE_RE = re.compile(
    r"\d[\d.,]*(?: \d{3})*\s?(?:mln|million|mlrd|ming|so.?m|sum|\$|usd|dollar|млн|сум)", re.IGNORECASE
)
PRICE_REPLY = "Narx mahsulot va xizmat turiga qarab belgilanadi."
# Patent: davlat bojlari mahsulot/xizmat turlari (klasslar) soniga bogʻliq (egasi, 2026-12-11).
PATENT_PRICE_REPLY = "Narx va davlat bojlari mahsulot va xizmatlaringiz turlari soniga qarab belgilanadi."
_PATENT_RE = re.compile(r"patent|tovar belgi|boj", re.IGNORECASE)
_PHONE_ASK_RE = re.compile(r"raqam|telefon|qo.ng.iroq|номер|телефон|позвон", re.IGNORECASE)
_CALLBACK_REQUEST_RE = re.compile(
    r"\b(?:qo[ʻ‘’'ʼ]?ng[ʻ‘’'ʼ]?iroq\s+qil(?:ing|ib\s+yuboring)"
    r"|перезвоните|(?:по)?звоните\s+мне)\b",
    re.IGNORECASE,
)
_NO_CALLBACK_RE = re.compile(
    r"\b(?:qo[ʻ‘’'ʼ]?ng[ʻ‘’'ʼ]?iroq\s+qilmang|yozmang|bezovta\s+qilmang"
    r"|не\s+(?:звоните|перезванивайте|надо\s+звонить))\b",
    re.IGNORECASE,
)
_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]*\s*")


_LEAD_DATA_RE = re.compile(r"\[LEAD_DATA:\s*(\{.{0,1500}?\})\s*\]", re.DOTALL)
_PHONE_RE = re.compile(r"(?:\+?998[\s-]?)?\(?\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}")
_NUMBER_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mln|million|млн|ming|k|\$|usd|dollar|so.?m|sum)?", re.IGNORECASE)


@dataclass
class DMLead:
    data: Dict[str, str] = field(default_factory=dict)
    serious: bool = True

    def missing(self) -> List[str]:
        return [f for f in FIELDS if not (self.data.get(f) or "").strip()]

    @property
    def complete(self) -> bool:
        return not self.missing()


# amoCRMʼga oxirgi yozilgan maʼlumot nusxasi (sender -> maydonlar). Yangi maydon chiqsa,
# Hunter shu lidga izoh qoʻshadi (telefon + ig:<id> dedup), yangi lid ochilmaydi.
_synced: Dict[str, tuple] = {}
# "Jiddiy emas" xabari bir marta yuborilgan suhbatlar.
_finalized: Dict[str, str] = {}
# Yigʻilgan maʼlumot (DB tarixida teglar saqlanmaydi; restartdan keyin LLM tarixdan qayta oladi).
_state: Dict[str, DMLead] = {}


def autoreply_enabled() -> bool:
    """Mijozga DM yuborish faqat egasi tasdiqlab envʼni yoqqanda."""
    return os.getenv("INSTAGRAM_DM_AUTOREPLY", "0").strip().lower() in {"1", "true", "yes", "on"}


def extract_phone(text: str) -> str:
    m = _PHONE_RE.search(text or "")
    if not m:
        return ""
    digits = re.sub(r"\D", "", m.group(0))
    if len(digits) == 9:
        digits = "998" + digits
    return f"+{digits}" if len(digits) == 12 and digits.startswith("998") else ""


def parse_lead_data(reply: str) -> Optional[dict]:
    m = _LEAD_DATA_RE.search(reply or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def merge(lead: DMLead, parsed: Optional[dict], user_text: str) -> DMLead:
    """LLM teglari + mijoz matnidagi telefonni yigʻadi; boʻsh qiymat eskisini oʻchirmaydi."""
    if parsed:
        for f in FIELDS:
            val = str(parsed.get(f) or "").strip()
            if val:
                lead.data[f] = val[:200]
        if parsed.get("serious") is False:
            lead.serious = False
    phone = extract_phone(user_text) or extract_phone(lead.data.get("phone", ""))
    if phone:
        lead.data["phone"] = phone
    elif lead.data.get("phone"):
        lead.data.pop("phone")  # LLM oʻylab topgan/notoʻgʻri raqam lid ochmasin
    return lead


def budget_usd(text: str) -> Optional[float]:
    """Taxminiy budjetni USD ga keltiradi; aniqlab boʻlmasa None."""
    m = _NUMBER_RE.search((text or "").replace(" ", ""))
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "").lower()
    if unit in {"mln", "million", "млн"}:
        value *= 1_000_000
    elif unit in {"ming", "k"}:
        value *= 1_000
    if unit in {"$", "usd", "dollar"}:
        return value
    if value >= 100_000 or unit.startswith("so") or unit == "sum" or unit in {"mln", "million", "млн"}:
        return value / USD_TO_UZS
    return value  # kichik son, birliksiz — dollar deb olinadi


def quality_of(lead: DMLead) -> str:
    if not lead.serious:
        return "jiddiy emas"
    usd = budget_usd(lead.data.get("budget", ""))
    if usd is not None and usd < LOW_BUDGET_USD:
        return "past budjet"
    return "tayyor"


def status_of(lead: DMLead) -> str:
    """amoCRM manbasi va xabar uchun holat: sifat + toʻliqlik."""
    quality = quality_of(lead)
    if quality == "tayyor" and not lead.complete:
        return "maʼlumot yigʻilmoqda"
    return quality


def suggest_service(activity: str) -> str:
    a = (activity or "").lower()
    for key, service in SERVICE_MAP.items():
        if key in a:
            return service
    return DEFAULT_SERVICE


def summary(lead: DMLead, history: List[Dict[str, str]], last_text: str) -> str:
    d = lead.data
    lines = [
        f"Ism: {d.get('name', '-')}",
        f"Telefon: {d.get('phone', '-')}",
        f"Faoliyat: {d.get('activity', '-')}",
        f"Ehtiyoj: {d.get('need', '-')}",
        f"Budjet: {d.get('budget', '-')}",
        f"Tavsiya xizmat: {suggest_service(d.get('activity', ''))}",
        f"Sifat: {status_of(lead)}",
        "",
        "Suhbat (oxirgi xabarlar):",
    ]
    for h in history[-8:]:
        who = "Mijoz" if h.get("role") == "user" else "Oisha"
        lines.append(f"{who}: {(h.get('content') or '')[:200]}")
    lines.append(f"Mijoz: {last_text[:200]}")
    return "\n".join(lines)


def rebuild_lead(history: List[Dict[str, str]]) -> DMLead:
    """Oldingi Oisha javoblaridagi LEAD_DATA teglaridan holatni tiklaydi (restartga chidamli)."""
    lead = DMLead()
    for h in history:
        if h.get("role") == "assistant":
            merge(lead, parse_lead_data(h.get("content", "")), "")
        else:
            phone = extract_phone(h.get("content", ""))
            if phone:
                lead.data["phone"] = phone
    return lead


def user_turns(history: List[Dict[str, str]]) -> int:
    """Oldingi suhbatda mijoz yozgan xabarlar soni (joriy xabar hisobga kirmaydi)."""
    return sum(1 for h in history if h.get("role") != "assistant")


def phone_ask_allowed(history: List[Dict[str, str]], user_text: str, lead: DMLead) -> bool:
    """Raqam soʻrash vaqti keldimi: mijoz yetarli javob berdi yoki oʻzi raqam/qoʻngʻiroq tilasa."""
    if _NO_CALLBACK_RE.search(user_text or "") or lead.data.get("phone") or extract_phone(user_text):
        return False
    if _CALLBACK_REQUEST_RE.search(user_text or ""):
        return True  # mijoz aniq qayta qoʻngʻiroq soʻradi
    return user_turns(history) >= PHONE_ASK_AFTER_TURNS


def _filter_sentences(reply: str, bad: "re.Pattern[str]", fallback: str) -> str:
    """bad ga mos gaplarni olib tashlaydi; LEAD_DATA tegi saqlanadi."""
    tag = _LEAD_DATA_RE.search(reply or "")
    body = _LEAD_DATA_RE.sub("", reply or "").strip()
    kept = [s for s in _SENTENCE_RE.findall(body) if not bad.search(s)]
    text = "".join(kept).strip() or fallback
    return f"{text}\n{tag.group(0)}" if tag else text


def price_reply_for(text: str) -> str:
    """Narx savoliga raqamsiz javob: patent boʻlsa davlat bojlari ham tilga olinadi."""
    return PATENT_PRICE_REPLY if _PATENT_RE.search(text or "") else PRICE_REPLY


def drop_price_figures(reply: str, user_text: str = "") -> str:
    """Narx raqami bor gaplarni olib tashlaydi (Oisha narx aytmaydi)."""
    body = _LEAD_DATA_RE.sub("", reply or "")
    if not _PRICE_FIGURE_RE.search(body):
        return reply
    answer = price_reply_for(f"{user_text} {body}")
    cleaned = _filter_sentences(reply, _PRICE_FIGURE_RE, answer)
    if "qarab belgilanadi" not in cleaned:
        cleaned = f"{answer} {cleaned}"  # olib tashlangan narx oʻrniga javob
    return cleaned


def drop_early_phone_ask(reply: str) -> str:
    """Erta raqam soʻragan gaplarni olib tashlaydi; LEAD_DATA tegi saqlanadi."""
    return _filter_sentences(reply, _PHONE_ASK_RE, FALLBACK_REPLY)


async def generate_reply(user_text: str, history: List[Dict[str, str]], lead: DMLead) -> str:
    known = {k: v for k, v in lead.data.items() if v}
    hist = "\n".join(
        f"{'Mijoz' if h.get('role') == 'user' else 'Oisha'}: {h.get('content', '')}" for h in history[-8:]
    )
    hint = ""
    if lead.data.get("activity"):
        hint = f"\nFaoliyatga mos xizmat: {suggest_service(lead.data['activity'])}."
    allowed = phone_ask_allowed(history, user_text, lead)
    stage = (
        "\nBosqich: raqam yoki qulay vaqtni soʻrash mumkin."
        if allowed
        else "\nBosqich: hali raqam SOʻRAMA. Avval savoliga javob ber va bitta aniqlovchi savol ber."
    )
    prompt = (
        f"Maʼlum maʼlumot: {json.dumps(known, ensure_ascii=False)}\n"
        f"Yetishmayapti: {', '.join(lead.missing()) or 'hech narsa'}{hint}{stage}\n\n"
        "Oldingi avtomatik javob yoki savolni takrorlama. Mijozning yangi savoliga javob ber.\n"
        f"Suhbat:\n{hist}\nMijoz: {user_text}\n\nOisha javobi:"
    )
    try:
        from src.services.utils.free_ai_router import get_free_ai_router

        result = await get_free_ai_router().generate_text(
            prompt, system=SYSTEM_PROMPT, max_tokens=300, temperature=0.5
        )
        text = (result.text or "").strip()
        if text:
            text = drop_price_figures(text, user_text)
            return text if allowed else drop_early_phone_ask(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[DM-MANAGER] LLM fallback", error=type(exc).__name__)
    return FALLBACK_REPLY


async def handle_dm(
    sender_id: str,
    text: str,
    history: List[Dict[str, str]],
) -> tuple[str, DMLead, Optional[str]]:
    """Bitta DMʼni qayta ishlaydi.

    Qaytaradi: (Oisha javobi teglar bilan, lid holati, natija):
    natija = "created" (ism+telefon bilan lid ochildi) | "updated" (shu lidga izoh qoʻshildi)
    | "not_serious" | None (oʻzgarish yoʻq).
    """
    lead = _state.get(sender_id) or rebuild_lead(history)
    _state[sender_id] = lead
    reply = await generate_reply(text, history, lead)
    merge(lead, parse_lead_data(reply), text)

    has_contact = bool(lead.data.get("name") and lead.data.get("phone"))
    if not has_contact:
        if not lead.serious and sender_id not in _finalized:
            _finalized[sender_id] = "not_serious"
            await asyncio.to_thread(notify_lead, sender_id, lead, history, text, None)
            return reply, lead, "not_serious"
        return reply, lead, None

    # Ism + telefon bor: lid darhol ochiladi; qolgan maydonlar keyin shu lidga izoh boʻladi.
    snapshot = tuple(lead.data.get(f, "") for f in FIELDS) + (lead.serious,)
    previous = _synced.get(sender_id)
    if previous == snapshot:
        return reply, lead, None

    from src.services.core.instagram.lead_qualifier import sync_lead_to_amocrm

    lead_id = await sync_lead_to_amocrm(
        name=lead.data["name"],
        phone=lead.data["phone"],
        details=summary(lead, history, text),
        source=f"Instagram Direct ({status_of(lead)})",
        ig_user_id=sender_id,
    )
    if lead_id is None:
        # Hunter pending qoldirgan boʻlishi mumkin — keyingi xabarda qayta urinadi.
        logger.warning("[DM-MANAGER] amoCRM lead not synced yet", sender_id=sender_id)
        return reply, lead, None
    _synced[sender_id] = snapshot
    became_complete = lead.complete and previous is not None and "" in previous[: len(FIELDS)]
    became_not_serious = not lead.serious and previous is not None and previous[-1] is True
    if previous is None or became_complete or became_not_serious:
        await asyncio.to_thread(notify_lead, sender_id, lead, history, text, lead_id)
    return reply, lead, "created" if previous is None else "updated"


def notify_lead(
    sender_id: str,
    lead: DMLead,
    history: List[Dict[str, str]],
    last_text: str,
    lead_id: Optional[int],
) -> None:
    """CRM guruhiga yangi / tayyor / past sifatli lid xabari."""
    import html

    from src.services.core.instagram_agent import post_crm_message

    esc = html.escape
    quality = quality_of(lead)
    if quality == "jiddiy emas":
        title = "🚫 INSTAGRAM DIRECT: jiddiy boʻlmagan suhbat"
    elif lead.complete:
        title = "✅ INSTAGRAM DIRECT: tayyor lid"
    else:
        title = "🆕 INSTAGRAM DIRECT: yangi lid (maʼlumot yigʻilmoqda)"
    if quality == "past budjet":
        title += " ⚠️ toʻlov qobiliyati past"
    d = lead.data
    body = (
        f"<b>{title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Ism:</b> {esc(d.get('name', '-'))}\n"
        f"📞 <b>Telefon:</b> {esc(d.get('phone', '-'))}\n"
        f"🏢 <b>Faoliyat:</b> {esc(d.get('activity', '-'))}\n"
        f"🎯 <b>Ehtiyoj:</b> {esc(d.get('need', '-'))}\n"
        f"💰 <b>Budjet:</b> {esc(d.get('budget', '-'))}\n"
        f"🧩 <b>Tavsiya:</b> {esc(suggest_service(d.get('activity', '')))}\n"
        f"🆔 <b>IG ID:</b> <code>{esc(sender_id)}</code>\n"
    )
    if lead_id:
        body += f"📋 <b>amoCRM lid:</b> <code>{lead_id}</code>\n"
    body += f"💬 <b>Oxirgi xabar:</b> <i>{esc(last_text[:300])}</i>"
    post_crm_message(body)
