"""Astra routing for inbound Instagram conversations only."""
import json
import os
import re

from src.services.core.instagram.dm_policy import SYSTEM_PROMPT, parse_lead_data
from src.services.core.jamoa_ritm.astra import generate_answer

SALES = (
    " Use consultative SPIN selling in natural Uzbek. Ask only one relevant question. "
    "Understand the business, problem, impact and desired outcome without forcing a script. "
    "When visual consistency matters explain Visual Identity System in simple terms. "
    "Handle objections respectfully. Never invent portfolio, prices, discounts, deadlines, "
    "guarantees, availability or booked meetings. Ask about timing, decision maker and budget "
    "only when relevant. Offer a conversation with a manager when ready. Never pressure. "
    "Use only explicit customer facts. Do not echo phone numbers or private data in the visible answer. "
    "Do not repeat questions. Follow the supplied channel limits and output format."
)
_UNSAFE = re.compile(
    r"https?://|www\.|\+?\d[\d ()-]{7,}\d|\d\s*%|(?:chegirma|kafolat)\s+(?:ber|qil)|"
    r"\d+\s*(?:kun|hafta|soat)\w*\s+(?:tayyor|bitir)|\[LEAD_DATA",
    re.IGNORECASE,
)


def enabled() -> bool:
    return os.getenv("INSTAGRAM_ASTRA_ENABLED") == "1"


async def decision(system: str, payload: dict) -> dict | None:
    raw = await generate_answer(system + SALES, json.dumps(payload, ensure_ascii=False), instagram=True)
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        return None
    if any(_UNSAFE.search(data.get(key, "")) for key in ("public", "dm", "text")):
        return None
    return data


async def direct(prompt: str, history: list, message: str) -> str:
    from src.services.core.instagram.dm_manager import extract_phone

    raw = await generate_answer(SYSTEM_PROMPT + SALES, prompt, instagram=True)
    data = parse_lead_data(raw)
    body, _, tag = raw.partition("[LEAD_DATA:")
    if not data or not body.strip() or len(body) > 850 or _UNSAFE.search(body):
        return ""
    if not isinstance(data.get("service_request"), bool) or not isinstance(data.get("serious"), bool):
        return ""
    if raw.count("[LEAD_DATA:") != 1 or not tag.rstrip().endswith("]"):
        return ""
    evidence = [message, *(h.get("content", "") for h in reversed(history) if h.get("role") == "user")]
    for field in ("name", "activity", "need", "budget"):
        value = data.get(field)
        if not isinstance(value, str) or not any(value.casefold() in text.casefold() for text in evidence):
            data[field] = ""
    data["phone"] = next((p for text in evidence if (p := extract_phone(text))), "")
    return body.strip() + "\n[LEAD_DATA: " + json.dumps(data, ensure_ascii=False) + "]"
