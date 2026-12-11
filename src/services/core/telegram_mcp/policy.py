from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


# Each entry was reviewed against baxtiyorjongaziyev/telegram-mcp. Annotation
# alone is deliberately insufficient: a newly added tool must be reviewed here
# before Oisha can invoke it without owner approval.
READ_ALLOWLIST = frozenset(
    {
        "export_contacts",
        "get_admins",
        "get_banned_users",
        "get_blocked_users",
        "get_bot_info",
        "get_chat",
        "get_chats",
        "get_common_chats",
        "get_contact_chats",
        "get_contact_ids",
        "get_direct_chat_by_contact",
        "get_drafts",
        "get_folder",
        "get_full_chat",
        "get_full_user",
        "get_gif_search",
        "get_history",
        "get_invite_link",
        "get_last_interaction",
        "get_me",
        "get_media_info",
        "get_message_context",
        "get_message_link",
        "get_message_reactions",
        "get_message_read_by",
        "get_messages",
        "get_participants",
        "get_pinned_messages",
        "get_privacy_settings",
        "get_recent_actions",
        "get_scheduled_messages",
        "get_sticker_sets",
        "get_user_photos",
        "get_user_status",
        "list_accounts",
        "list_chats",
        "list_contacts",
        "list_folders",
        "list_inline_buttons",
        "list_messages",
        "list_topics",
        "resolve_username",
        "search_contacts",
        "search_global",
        "search_messages",
        "search_public_chats",
        "wait_for_new_message",
        "wait_for_settled_message",
    }
)

DESTRUCTIVE_PREFIXES = (
    "ban",
    "block",
    "delete",
    "discard",
    "kick",
    "leave",
    "remove",
    "revoke",
    "unpin",
)


# Egasi tasdiqsiz ishlashiga ruxsat bergan amallar. Bajarilgach @jonairobot ga
# faqat xabarnoma boradi (tugmasiz). Roʻyxat TELEGRAM_MCP_AUTO_TOOLS da (.env),
# kodga tegmasdan oʻzgartiriladi. Biroq NEVER_AUTO dagi amallar (yuborish, javob,
# forward, tahrir, oʻchirish, bloklash, ban, guruhdan chiqish/qoʻshilish, taklif,
# admin, maxfiylik, profil, guruh/kanal ochish, tugma bosish, rejalashtirilgan
# xabar) roʻyxatga yozilsa ham har doim tasdiq bilan qoladi.
DEFAULT_AUTO_TOOLS = frozenset(
    {"add_contact", "import_contacts", "save_draft", "mark_as_read", "mute_chat", "unmute_chat"}
)
CONTACT_TOOLS = frozenset({"add_contact", "import_contacts"})
NEVER_AUTO_PREFIXES = (
    "send_", "reply_", "forward_", "edit_", "delete_", "block", "unblock", "ban", "unban",
    "kick", "leave", "join", "import_chat_invite", "invite", "promote", "demote", "set_",
    "update_", "create_", "press_", "pin", "unpin", "remove", "revoke", "discard",
    "subscribe", "export_chat_invite", "upload", "archive", "unarchive", "toggle_",
    "enable_", "add_chat_to_folder", "delete", "reorder",
)
AUTO_TOOLS_ENV = "TELEGRAM_MCP_AUTO_TOOLS"


def never_auto(name: str) -> bool:
    return (name or "").strip().lower().startswith(NEVER_AUTO_PREFIXES)


def parse_auto_tools(value: str | None) -> frozenset[str]:
    """Config qiymatidan tasdiqsiz amallar roʻyxati; xavfli nomlar tashlab yuboriladi."""
    if value is None:
        return DEFAULT_AUTO_TOOLS
    names = {item.strip() for item in value.split(",") if item.strip()}
    rejected = sorted(n for n in names if never_auto(n))
    if rejected:
        logger.warning("%s: tasdiqsiz ishlay olmaydigan amallar eʼtiborsiz: %s", AUTO_TOOLS_ENV, rejected)
    return frozenset(n for n in names if not never_auto(n))


def auto_tools() -> frozenset[str]:
    return parse_auto_tools(os.getenv(AUTO_TOOLS_ENV))


@dataclass(frozen=True)
class ToolDecision:
    automatic: bool
    risk: str
    reason: str
    notify_owner: bool = False


def _annotation_value(annotations: Any, name: str) -> bool:
    if annotations is None:
        return False
    if isinstance(annotations, dict):
        value = annotations.get(name)
        if value is None:
            snake_name = name.replace("Hint", "_hint")
            value = annotations.get(snake_name)
        return value is True
    return getattr(annotations, name, False) is True


def classify_tool(
    name: str, annotations: Any = None, auto: frozenset[str] | None = None
) -> ToolDecision:
    normalized = (name or "").strip()
    allowed_auto = auto_tools() if auto is None else auto
    kind = "contact" if normalized in CONTACT_TOOLS else "auto"
    if normalized in allowed_auto and not never_auto(normalized):
        return ToolDecision(
            automatic=True,
            risk=kind,
            reason="owner-approved automation: runs without approval, owner gets a notice",
            notify_owner=True,
        )
    if normalized in CONTACT_TOOLS:
        return ToolDecision(
            automatic=False,
            risk="contact",
            reason="contact add removed from automation by config",
        )
    annotated_read = _annotation_value(annotations, "readOnlyHint")
    if annotated_read and normalized in READ_ALLOWLIST:
        return ToolDecision(
            automatic=True,
            risk="read",
            reason="trusted read annotation and reviewed local allowlist",
        )

    lowered = normalized.lower()
    risk = (
        "destructive"
        if lowered.startswith(DESTRUCTIVE_PREFIXES)
        or _annotation_value(annotations, "destructiveHint")
        else "mutation"
    )
    return ToolDecision(
        automatic=False,
        risk=risk,
        reason="owner approval required by deny-by-default policy",
    )


# --- Jamoa ichidagi xabarlar tasdiqsiz (egasi, 2026-12-11: "Faqat jamoa uchun") ---
# Faqat matnli xabar amallari. Fayl yuboruvchi amallar (send_file, send_voice,
# send_album, send_sticker) bu yerda YOʻQ: ular serverdagi faylni yuboradi va
# tasdiqsiz boʻlsa server fayllari tashqariga chiqib ketishi mumkin.
TEAM_AUTO_TOOLS = frozenset(
    {
        "send_message",
        "reply_to_message",
        "edit_message",
        "send_reaction",
        "send_scheduled_message",
        "create_poll",
        "pin_message",
        "forward_message",
        "forward_messages",
    }
)
# Ichki jamoa guruhlari (egasi tasdiqlagan roʻyxat). TELEGRAM_MCP_TEAM_CHATS
# berilsa, guruhlar roʻyxati shu bilan almashtiriladi; xodimlarning shaxsiy
# chatlari har doim team_roster dan olinadi.
DEFAULT_TEAM_GROUPS = frozenset(
    {
        -1003854308552,  # Sotuv Bolim - Sales | Jon Agency
        -1003792973489,  # Biznes asisstant
        -1003114662117,  # Loyihalar | Jon.Branding
        -1003608624065,  # Jon Branding | Marketing
        -1003967389019,  # Moliya - Jon (Kirim Chiqim)
    }
)
TEAM_CHATS_ENV = "TELEGRAM_MCP_TEAM_CHATS"
_TEAM_TARGET_KEYS = {"forward_message": "to_chat_id", "forward_messages": "to_chat_id"}


def _normalize_chat(value: Any) -> int | str | None:
    """Chat ID ni solishtirish uchun: son yoki kichik harfli @username."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.lstrip("-").isdigit():
        return int(text)
    if text.startswith("@"):
        return text.lower()
    return None  # boshqa koʻrinishdagi nom (masalan "me") jamoa deb hisoblanmaydi


def parse_team_groups(value: str | None) -> frozenset[int | str]:
    if value is None:
        return frozenset(DEFAULT_TEAM_GROUPS)
    items = {_normalize_chat(item) for item in value.split(",")}
    return frozenset(item for item in items if item is not None)


# Ishdan ketgan xodimlar: team_roster da hali bor boʻlsa ham jamoa chati
# hisoblanmaydi, ularga xabar tasdiq bilan ketadi (egasi, 2026-12-11).
FORMER_STAFF_SLUGS = frozenset({"ahroriy", "beslan"})


def team_member_chats() -> frozenset[int | str]:
    """Faol xodimlarning Telegram ID va @username lari (yagona xodimlar roʻyxatidan)."""
    try:
        from src.services.core.crm.team_roster import get_active_staff

        staff = get_active_staff(include_owner=True)
    except Exception:
        logger.warning("team_roster oʻqilmadi: jamoa shaxsiy chatlari tasdiqsiz emas", exc_info=True)
        return frozenset()
    chats: set[int | str] = set()
    for member in staff:
        if member.slug in FORMER_STAFF_SLUGS:
            continue
        if member.tg_user_id:
            chats.add(int(member.tg_user_id))
        handle = (member.tg_username or "").strip()
        if handle:
            chats.add(("@" + handle.lstrip("@")).lower())
    return frozenset(chats)


def team_chats() -> frozenset[int | str]:
    return parse_team_groups(os.getenv(TEAM_CHATS_ENV)) | team_member_chats()


def team_target(name: str, arguments: dict[str, Any] | None) -> int | str | None:
    if not arguments:
        return None
    key = _TEAM_TARGET_KEYS.get(name, "chat_id")
    return _normalize_chat(arguments.get(key))


def classify_call(
    name: str,
    annotations: Any = None,
    arguments: dict[str, Any] | None = None,
    *,
    auto: frozenset[str] | None = None,
    team: frozenset[int | str] | None = None,
) -> ToolDecision:
    """classify_tool + jamoa qoidasi: jamoa chatiga matnli xabar tasdiqsiz ketadi."""
    decision = classify_tool(name, annotations, auto)
    if decision.automatic:
        return decision
    normalized = (name or "").strip()
    if normalized not in TEAM_AUTO_TOOLS:
        return decision
    target = team_target(normalized, arguments)
    allowed = team_chats() if team is None else team
    if target is not None and target in allowed:
        return ToolDecision(
            automatic=True,
            risk="team",
            reason="team chat: owner allowed internal messages without approval",
            notify_owner=True,
        )
    return decision
