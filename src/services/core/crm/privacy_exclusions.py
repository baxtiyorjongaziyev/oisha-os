"""Owner-managed CRM privacy exclusions, kept outside source control."""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)


class PrivacyExcluded(Exception):
    """Stop the entire bridge operation, including media preparation."""


def is_private_merge(decision, **identities):
    if is_private_contact(**identities):
        return True
    return any(is_private_contact(
        lead_id=getattr(decision, f"{side}_lead_id", None),
        contact_id=getattr(decision, f"{side}_contact_id", None),
    ) for side in ("source", "target"))


def is_private_contact(*, user_id=None, phone=None, username=None, lead_id=None, contact_id=None):
    """Reload on every check so operational exclusions take effect immediately.

    A missing default file is an empty policy. A configured but unreadable or
    invalid policy blocks CRM forwarding until repaired, rather than leaking.
    """
    configured = os.getenv("CRM_PRIVACY_EXCLUSIONS_PATH")
    path = Path(configured or "data/crm_privacy_exclusions.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or any(
            not isinstance(values, list) for values in data.values()
        ):
            raise ValueError("Invalid privacy policy")
    except FileNotFoundError:
        return bool(configured)
    except (OSError, ValueError):
        logger.error("CRM privacy policy unavailable; suppressing CRM forwarding")
        return True
    identities = {
        "user_ids": str(user_id or ""), "lead_ids": str(lead_id or ""),
        "contact_ids": str(contact_id or ""),
        "phones": re.sub(r"\D", "", str(phone or "")),
        "usernames": str(username or "").lower().lstrip("@"),
    }
    for key, value in identities.items():
        if not value:
            continue
        candidates = {str(item).strip() for item in data.get(key, [])}
        if key == "phones":
            candidates = {re.sub(r"\D", "", item) for item in candidates}
        elif key == "usernames":
            candidates = {item.lower().lstrip("@") for item in candidates}
        if value in candidates:
            return True
    return False
