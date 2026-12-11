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
