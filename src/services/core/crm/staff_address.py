"""Xodimga koʻrinadigan matnda qanday murojaat qilinadi.

Egasi (2026-12-16): Shahnozaga har doim "Shahnozabonu" deb murojaat qilinadi,
"x" harfli shakl hech qayerda yozilmaydi.

Bu faqat odam oʻqiydigan matn uchun. amoCRM teg/maydon qiymati, slug, email va
kirib kelgan matnni tanish uchun aliaslar "Shahnoza" boʻlib qoladi (moslash buzilmasin).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

ADDRESS_NAMES: Dict[str, str] = {"shahnoza": "Shahnozabonu"}

# Slug yoʻq joylarda ism boʻyicha ham topiladi (kichik harfda).
_NAME_TO_SLUG: Dict[str, str] = {
    "shahnoza": "shahnoza",
    "shaxnoza": "shahnoza",
    "shahnoza abdijabborova": "shahnoza",
}


def address_name(slug: Optional[str], fallback: str = "") -> str:
    """`slug` (yoki ism) uchun murojaat ismi; roʻyxatda boʻlmasa `fallback`."""
    key = (slug or "").strip().lower()
    key = _NAME_TO_SLUG.get(key, key)
    if key in ADDRESS_NAMES:
        return ADDRESS_NAMES[key]
    return fallback or (slug or "")


def address_name_of(member: Any, fallback: str = "") -> str:
    """StaffMember, Manager yoki dict (`slug`/`key`/`name`) uchun murojaat ismi."""
    if member is None:
        return fallback
    if isinstance(member, dict):
        slug = member.get("slug") or member.get("key")
        name = member.get("name")
    else:
        slug = getattr(member, "slug", None) or getattr(member, "key", None)
        name = getattr(member, "name", None)
    full = str(name or "").strip()
    first = full.split()[0] if full else ""
    for candidate in (slug, full, first):
        if candidate and _NAME_TO_SLUG.get(str(candidate).strip().lower(), str(candidate).strip().lower()) in ADDRESS_NAMES:
            return address_name(str(candidate))
    return first or fallback or str(slug or "")
