"""Helper methods for Meta Graph API messaging, likes, and comments."""
from __future__ import annotations

import requests
import structlog
from src.services.core.instagram.graph_version import graph_base

logger = structlog.get_logger("InstagramAPIHelpers")


def send_ig_message_payload(recipient_payload: dict, text: str, access_token: str, log_tag: str) -> bool:
    if not access_token or not recipient_payload:
        logger.warning("[META] %s skipped: access_token or recipient missing", log_tag)
        return False
    url = f"{graph_base()}/me/messages"
    try:
        resp = requests.post(
            url,
            json={"recipient": recipient_payload, "message": {"text": text}},
            headers={"Content-Type": "application/json"},
            params={"access_token": access_token},
            timeout=15,
        )
        if resp.status_code == 200:
            logger.info("[META] %s sent successfully", log_tag)
            return True
        logger.error("[META] %s failed", log_tag, status_code=resp.status_code, body=resp.text)
    except Exception as exc:
        logger.error("[META] %s exception", log_tag, error=str(exc))
    return False


def like_comment(comment_id: str, access_token: str) -> bool:
    """Likes a comment on Instagram via Graph API."""
    if not access_token:
        logger.warning("[META] PAGE_ACCESS_TOKEN not set, comment like not sent")
        return False

    url = f"{graph_base()}/{comment_id}/likes"
    params = {"access_token": access_token}

    try:
        resp = requests.post(url, params=params, timeout=10)
        if resp.status_code == 200:
            logger.info("[META] Comment liked successfully", comment_id=comment_id)
            return True
        logger.error("[META] Failed to like comment", status_code=resp.status_code, body=resp.text)
        return False
    except Exception as exc:
        logger.error("[META] Exception in like_comment", error=str(exc))
        return False


def reply_to_comment(comment_id: str, text: str, access_token: str) -> bool:
    """Replies to a comment on Instagram."""
    if not access_token:
        logger.warning("[META] PAGE_ACCESS_TOKEN not set, comment reply not sent")
        return False

    url = f"{graph_base()}/{comment_id}/replies"
    params = {
        "message": text,
        "access_token": access_token,
    }

    try:
        resp = requests.post(url, params=params, timeout=10)
        if resp.status_code == 200:
            logger.info("[META] Comment reply sent successfully", comment_id=comment_id)
            return True
        logger.error("[META] Failed to send comment reply", status_code=resp.status_code, body=resp.text)
        return False
    except Exception as exc:
        logger.error("[META] Exception in reply_to_comment", error=str(exc))
        return False


def hide_comment(comment_id: str, access_token: str) -> bool:
    """Izohni yashiradi: muallif oʻzi koʻradi, boshqalar koʻrmaydi (raqam ochiq qolmasin)."""
    if not access_token:
        return False
    try:
        resp = requests.post(f"{graph_base()}/{comment_id}",
                             params={"hide": "true", "access_token": access_token}, timeout=10)
        if resp.status_code == 200:
            return True
        logger.error("[META] Izoh yashirilmadi", comment_id=comment_id, status_code=resp.status_code)
    except requests.RequestException as exc:
        logger.error("[META] Izoh yashirishda xato", error=type(exc).__name__)
    return False


def fetch_media_caption(media_id: str, access_token: str) -> str:
    """Fetches the caption of the post a comment belongs to (for reply context)."""
    if not media_id or not access_token:
        return ""
    url = f"{graph_base()}/{media_id}"
    params = {"fields": "caption", "access_token": access_token}
    try:
        resp = requests.get(url, params=params, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("caption", "") or ""
        logger.warning("[META] Failed to fetch media caption", status_code=resp.status_code)
    except Exception as exc:
        logger.error("[META] Exception in fetch_media_caption", error=str(exc))
    return ""
