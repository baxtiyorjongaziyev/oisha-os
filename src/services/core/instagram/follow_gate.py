"""Obuna-darvoza: izohdagi kalit soʻz -> DM -> obuna tekshiruvi -> havola -> ixtiyoriy lid.

Meta qoidalari (developers.facebook.com, 2026-12-07 tekshirildi):
- Private Reply izohdan keyin 7 kun ichida, FAQAT bitta matnli xabar. Tugma yuborib boʻlmaydi.
- `is_user_follow_business` faqat foydalanuvchi DM yozgandan (rozilik) keyin oʻqiladi.
- Keyingi xabarlar foydalanuvchi yozgandan keyin 24 soat ichida; tugma = generic template.
Shu sababli: birinchi DM "obuna boʻling va «tayyor» deb yozing" deydi, javobdan keyin
tekshiramiz, obuna boʻlmasa [Obuna boʻldim] postback tugmasi yuboriladi.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, Optional

import requests
import structlog

from src.services.core.instagram import follow_gate_store as store
from src.services.core.instagram.graph_version import graph_base

logger = structlog.get_logger("InstagramFollowGate")

PREFIX = "FG1"
CHECK_FAILED = "Hozir tekshira olmadim. Birozdan keyin tugmani qayta bosing."
_SHORTCODE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/([\w-]+)")
_PHONE = re.compile(r"\+?\d[\d\s()-]{7,}\d")


def _norm(text: str) -> str:
    text = (text or "").lower().replace("ʼ", "'").replace("‘", "'").replace("’", "'")
    return " ".join(re.sub(r"[^\w' ]+", " ", text).split())


def shortcode_of(permalink: Optional[str]) -> str:
    match = _SHORTCODE.search(permalink or "")
    return match.group(1) if match else ""


def keyword_matches(flow: Dict[str, Any], comment_text: str) -> bool:
    """Izoh kalit soʻzning oʻzi yoki u bilan boshlanadi ("NOM", "nom Luna")."""
    text = _norm(comment_text)
    return any(text == kw or text.startswith(kw + " ") for kw in (_norm(k) for k in flow["keywords"]) if kw)


def match_flow(permalink: Optional[str], comment_text: str) -> Optional[Dict[str, Any]]:
    """Aniq reelga bogʻlangan oqim umumiy oqimdan ustun."""
    code = shortcode_of(permalink)
    flows = [f for f in store.list_flows(active_only=True) if keyword_matches(f, comment_text)]
    exact = [f for f in flows if f.get("reel_shortcode") and f["reel_shortcode"] == code]
    general = [f for f in flows if not f.get("reel_shortcode")]
    return (exact or general or [None])[0]


def any_keyword(comment_text: str) -> bool:
    """Webhook permalink soʻrashdan oldin arzon tekshiruv."""
    return any(keyword_matches(f, comment_text) for f in store.list_flows(active_only=True))


def _payload(action: str, flow_id: int) -> str:
    return f"{PREFIX}:{action}:{flow_id}"


def _post(recipient: Dict[str, str], message: Dict[str, Any], token: str, tag: str) -> bool:
    if not token:
        return False
    try:
        resp = requests.post(
            f"{graph_base()}/me/messages", params={"access_token": token},
            json={"recipient": recipient, "message": message}, timeout=15,
        )
    except requests.RequestException as exc:
        logger.error("[IG-FG] send failed", tag=tag, error=type(exc).__name__)
        return False
    if resp.status_code != 200:
        logger.error("[IG-FG] send rejected", tag=tag, status=resp.status_code, body=resp.text[:300])
    return resp.status_code == 200


def _button_card(title: str, button: str, payload: str) -> Dict[str, Any]:
    return {"attachment": {"type": "template", "payload": {
        "template_type": "generic",
        "elements": [{"title": title[:80], "buttons": [
            {"type": "postback", "title": button[:20], "payload": payload}]}],
    }}}


def is_following(user_id: str, token: str) -> Optional[bool]:
    """None: Meta javob bermadi yoki rozilik yoʻq."""
    try:
        resp = requests.get(
            f"{graph_base()}/{user_id}",
            params={"fields": "is_user_follow_business", "access_token": token}, timeout=10,
        )
        if resp.status_code == 200:
            value = resp.json().get("is_user_follow_business")
            return value if isinstance(value, bool) else None
        logger.warning("[IG-FG] follow check rejected", status=resp.status_code, body=resp.text[:300])
    except (requests.RequestException, ValueError) as exc:
        logger.warning("[IG-FG] follow check failed", error=type(exc).__name__)
    return None


async def _send(user_id: str, message: Dict[str, Any], token: str, tag: str) -> bool:
    return await asyncio.to_thread(_post, {"id": user_id}, message, token, tag)


async def _notify(title: str, session: Dict[str, Any], text: str, outcome: str) -> None:
    from src.services.core.instagram_agent import notify_crm
    data = session.get("data") or {}
    await asyncio.to_thread(
        notify_crm, title, data.get("name") or "Foydalanuvchi", session["user_id"], text, outcome)


async def try_comment(
    permalink: Optional[str], *, comment_id: str, comment_text: str, commenter_id: str,
    commenter_name: str, access_token: str,
) -> Optional[str]:
    """None: hech qaysi oqimga tegishli emas. "sent" / "failed" / "held" (oldin ishlangan)."""
    flow = await asyncio.to_thread(match_flow, permalink, comment_text)
    if flow is None:
        return None
    if not await asyncio.to_thread(store.claim_comment, comment_id, flow["id"]):
        return "held"
    from src.services.core.instagram_agent import reply_to_comment
    sent = await asyncio.to_thread(_post, {"comment_id": comment_id}, {"text": flow["dm_text"]},
                                   access_token, "private reply")
    data = {"name": commenter_name, "video": flow.get("video_code") or shortcode_of(permalink),
            "comment": comment_text[:300]}
    session = {"user_id": commenter_id, "data": data}
    if sent:
        await asyncio.to_thread(store.set_session, commenter_id, flow["id"], "await_reply", data, restart=True)
        if flow.get("public_ack"):
            await asyncio.to_thread(reply_to_comment, comment_id, flow["public_ack"], access_token)
    outcome = flow["dm_text"] if sent else "DM YUBORILMADI. Izohga qoʻlda javob bering."
    await _notify(f"Instagram oqim {flow['name']}", session, comment_text, outcome)
    return "sent" if sent else "failed"


async def _check_and_deliver(session: Dict[str, Any], flow: Dict[str, Any], token: str) -> None:
    user_id = session["user_id"]
    follows = await asyncio.to_thread(is_following, user_id, token)
    if follows is None:
        await _send(user_id, _button_card(CHECK_FAILED, "Obuna boʻldim", _payload("CHECK", flow["id"])),
                    token, "check failed")
        return
    if not follows:
        await asyncio.to_thread(store.set_session, user_id, flow["id"], "await_follow", session["data"])
        await _send(user_id, _button_card(flow["not_following_text"], "Obuna boʻldim",
                                          _payload("CHECK", flow["id"])), token, "not following")
        return
    await asyncio.to_thread(store.set_session, user_id, flow["id"], "done", session["data"])
    text = f"{flow['material_text']}\n{flow['material_url']}".strip()
    if await _send(user_id, {"text": text}, token, "material") and flow.get("lead_enabled"):
        await _send(user_id, _button_card(flow["lead_offer_text"], "Ha, tekshiraylik",
                                          _payload("LEAD", flow["id"])), token, "lead offer")
    await _notify(f"Instagram oqim {flow['name']}", session, "Obuna tasdiqlandi", "Havola yuborildi")


def _niches(flow: Dict[str, Any]) -> list[str]:
    return [n.strip()[:20] for n in re.split(r"[,\n]", flow.get("lead_niches") or "") if n.strip()][:13]


async def _lead_step(session: Dict[str, Any], flow: Dict[str, Any], text: str, token: str) -> None:
    user_id, data, state = session["user_id"], dict(session["data"]), session["state"]
    if state == "lead_name":
        data["brand"] = text.strip()[:80]
        niches = _niches(flow)
        message: Dict[str, Any] = {"text": flow["lead_niche_ask"]}
        if niches:
            message["quick_replies"] = [{"content_type": "text", "title": n,
                                         "payload": _payload("NICHE", flow["id"])} for n in niches]
        await asyncio.to_thread(store.set_session, user_id, flow["id"], "lead_niche", data)
        await _send(user_id, message, token, "niche ask")
    elif state == "lead_niche":
        data["niche"] = text.strip()[:80]
        await asyncio.to_thread(store.set_session, user_id, flow["id"], "lead_phone", data)
        await _send(user_id, {"text": flow["lead_phone_ask"]}, token, "phone ask")
    elif state == "lead_phone":
        match = _PHONE.search(text)
        if not match:
            await _send(user_id, {"text": flow["lead_phone_ask"]}, token, "phone ask again")
            return
        data["phone"] = re.sub(r"[^\d+]", "", match.group(0))
        await asyncio.to_thread(store.set_session, user_id, flow["id"], "lead_done", data)
        await _save_lead({**session, "data": data}, flow)
        await _send(user_id, {"text": flow["lead_thanks"]}, token, "lead thanks")


async def _save_lead(session: Dict[str, Any], flow: Dict[str, Any]) -> None:
    from src.services.core.instagram.lead_qualifier import sync_lead_to_amocrm
    data, video = session["data"], session["data"].get("video") or flow["name"]
    details = (f"Manba: Instagram video {video}\nBrend nomi: {data.get('brand', '')}\n"
               f"Soha: {data.get('niche', '')}\nIzoh: {data.get('comment', '')}\nInstagram: {data.get('name', '')}")
    lead_id = None
    try:
        lead_id = await sync_lead_to_amocrm(
            data.get("name") or "Instagram", data["phone"], f"Instagram {video}: {data.get('brand', '')}",
            details, source=f"Instagram {video}", ig_user_id=session["user_id"])
    except Exception as exc:  # noqa: BLE001 - lid yoʻqolmasin, jamoa qoʻlda kiritadi
        logger.error("[IG-FG] amoCRM sync failed", error=type(exc).__name__)
    crm = f"AmoCRM lead: {lead_id}" if lead_id else "AMOCRMʼGA TUSHMADI, qoʻlda kiriting"
    await _notify(f"Instagram lid {video}", session, details, f"TELEFON: {data['phone']}. {crm}")


async def handle_message(user_id: str, text: str, token: str) -> bool:
    """True: xabar oqimga tegishli, oddiy AI javobi yozilmaydi."""
    session = await asyncio.to_thread(store.get_session, user_id)
    if not session or session["state"] in {"done", "lead_done"}:
        return False
    flow = await asyncio.to_thread(store.get_flow, session["flow_id"])
    if not flow:
        return False
    if session["state"] in {"await_reply", "await_follow"}:
        await _check_and_deliver(session, flow, token)
    else:
        await _lead_step(session, flow, text, token)
    return True


async def handle_postback(user_id: str, payload: str, token: str) -> bool:
    """[Obuna boʻldim] va [Ha, tekshiraylik] tugmalari. True: bizning tugma."""
    parts = (payload or "").split(":")
    if len(parts) != 3 or parts[0] != PREFIX or not parts[2].isdigit():
        return False
    flow = await asyncio.to_thread(store.get_flow, int(parts[2]))
    if not flow:
        return True
    session = await asyncio.to_thread(store.get_session, user_id) or {
        "user_id": user_id, "flow_id": flow["id"], "state": "await_follow", "data": {}}
    if parts[1] == "CHECK":
        await _check_and_deliver(session, flow, token)
    elif parts[1] == "LEAD" and flow.get("lead_enabled") and session["state"] == "done":
        await asyncio.to_thread(store.set_session, user_id, flow["id"], "lead_name", session["data"])
        await _send(user_id, {"text": flow["lead_name_ask"]}, token, "name ask")
    return True
