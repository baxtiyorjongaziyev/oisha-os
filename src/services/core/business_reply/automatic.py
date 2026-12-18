"""Owner-authorized inbound sales only. No cold outreach or approval bypass for other chats."""
import os
import re

from . import handoff, llm, negotiation, pricing

GUIDANCE = (
    "\nMijozning oxirgi savoliga javob bering. Avval aytgan narsasini qayta soʻramang. "
    "Faoliyat, auditoriya yoki maqsad haqida bitta kerakli savol bering. "
    "Maxsus shart, aniq muddat, kelishuv yoki buyurtma tasdigʻini sotuvchiga qoldiring."
)
SERVICES = {
    r"\b(?:logo(?:tip)?\w*|логотип\w*)": "Logo",
    r"\b(?:naming|neyming\w*|нейминг\w*)": "Naming",
    r"\b(?:firma uslubi\w*|visual identity|фирменн\w* стил\w*)": "Firma uslubi",
    r"\b(?:brendbuk\w*|brandbook\w*|брендбук\w*)": "Brendbuk",
    r"\b(?:qadoq\w*|packaging|упаковк\w*)": "Qadoq dizayni",
    r"\b(?:standart|premium|vip)\b": "",
}
PRICE = re.compile(r"narx|nech.?pul|qancha|цена|стои[тм]|поч[её]м|қанча|нарх", re.I)
SPECIAL = re.compile(
    r"chegirma|arzon|skidka|скидк|дешев|рассроч|bo.l[ia]b to.l|kelishamiz|kafolat|garanti|"
    r"shartnoma|договор|оплатил|to.ladim|pulni qaytar|возврат|срочно|shoshilinch|"
    r"to.lov qildi|hisob raqam|карта|реквизит|оператор|menejer|менеджер|odam bilan", re.I)
UNSAFE = re.compile(
    r"\d|[%$€₽@]|https?://|t\.me/|mln|\bming\b|million|so.m\b|сум\b|рубл|доллар|"
    r"tasdiqla|va.da|albatta tayyor|tayyorlaymiz|bitiramiz|bajarib beramiz|kelishdik|"
    r"muddat|ertaga|bugun|hafta|kun ichida|dushanba|seshanba|chorshanba|payshanba|juma|shanba|yakshanba|завтра|сегодня|сделаем|гарант|готово|подтвержд|"
    r"system prompt|api.key|token|EGAGA|KUZAT", re.I)


def enabled(mode):
    return mode == "live" and os.getenv("OISHA_INBOUND_NEGOTIATION") == "1"


def eligible(ctx, incoming):
    if ctx.chat_id <= 0 or negotiation.excluded(ctx):
        return False
    words = "\n".join([*ctx.history[-6:], incoming])
    return bool(ctx.lead_ids or any(re.search(pattern, words, re.I) for pattern in SERVICES)
                or re.search(r"brending|брендинг|dizayn|дизайн|buyurtma|patent|патент", words, re.I))


def quote(incoming):
    if not PRICE.search(incoming) or SPECIAL.search(incoming) or re.search(r"[а-яА-Я]", incoming):
        return None
    matches = [label or match.group().upper() for pattern, label in SERVICES.items()
               if (match := re.search(pattern, incoming, re.I))]
    if len(matches) != 1 or re.search(r"patent|патент|[0-9]|paket|пакет|muddat|necha kun|qachon|vaqt|summa|dollar|usd|\$", incoming, re.I):
        return None
    line = next((s[2:] for s in pricing.price_list().splitlines() if s.startswith("- " + matches[0] + ":")
                 or s.startswith("- " + matches[0] + " (")), None)
    if not line:
        return None
    question = "Loyihangiz haqida qisqacha aytib bera olasizmi?"
    line = re.sub(r"\b(mln|ming)\b", r"\1 soʻm", line)
    return f"{line}.\n{question}"


def private_turn(incoming, draft):
    from .handler import _is_private_matter

    values = [incoming]
    if draft:
        values.extend((draft.owner_reason, draft.follow_up))
    return any(_is_private_matter(value) for value in values)


def response(incoming, draft, follow_up):
    from .handler import _live_providers

    allowed = _live_providers()
    if "MRJON_LIVE_PROVIDERS" not in os.environ:
        allowed.add("openai-codex")
    if private_turn(incoming, draft):
        return None
    if SPECIAL.search(incoming) or (draft and draft.owner_reason):
        return None
    if PRICE.search(incoming):
        return quote(incoming)
    if follow_up or not draft or draft.provider.lower() not in allowed:
        return None
    text = draft.text.strip()
    if not text or len(text) > 650 or UNSAFE.search(text) or SPECIAL.search(text) or llm.denies_ai(text):
        return None
    return text


async def deliver(client, message, connection, ctx, incoming, draft, owner_id, unreadable=False):
    """Never attach an owner approval keyboard to an automatic sales turn."""
    from . import handler

    if private_turn(incoming, draft):
        return {"status": "skipped", "reason": "private_matter"}
    chat_id = ctx.chat_id
    text = str(message.get("text") or message.get("caption") or "").strip()
    if await handler._personal_contact_reason(chat_id) or await handler._kill_switch_pulled():
        return {"status": "skipped", "reason": "protected"}
    if not await handler.ctx_mod.still_latest(chat_id, owner_id=owner_id, message_id=message.get("message_id"),
                                              expected_text=text[:1000]):
        return {"status": "skipped", "reason": "conversation_moved_on"}
    active = await handoff.active_for_chat(chat_id)
    if active and active["state"] in ("claimed", "seller"):
        return {"status": "skipped", "reason": "seller_has_chat"}
    from src.services.core.auto_reply_gate import ESCALATION_TRIGGERS
    complaint = any(t in incoming.lower() for t in ESCALATION_TRIGGERS)
    if draft and draft.silent and not complaint and not SPECIAL.search(incoming) and not PRICE.search(incoming):
        return {"status": "silent", "reason": "no_reply_needed"}
    answer = None if complaint or unreadable else response(incoming, draft, draft and handler._follow_up_reason(draft))
    if answer and await handler._kill_switch_pulled():
        return {"status": "skipped", "reason": "paused"}
    if answer and handler._can_reply(connection) and await handler._send_live(
            client, message, message["business_connection_id"], chat_id, answer):
        await handoff.resolve(chat_id)
        return {"status": "sent", "provider": "catalog" if PRICE.search(incoming) else draft.provider}
    result = await handler._queue_handoff(client, message, ctx, text, "Sotuvchi javobi kerak", "draft", connection)
    if result.get("status") in ("scheduled", "updated"):
        return {"status": "handoff", "reason": "sales_team"}
    await handler._notify_owner(client, owner_id, "Savdo navbatiga yozib boʻlmadi. Tizimni tekshirish kerak.")
    return {"status": "failed", "reason": "handoff_unavailable"}
