"""Mijozga koʻrinadigan Instagram javoblari uchun model tanlovi.

2026-12-04 dry-run: umumiy roʻyxat oxiridagi Llama 8B «Menga nom kerak» degan
izohga «Ha, boʻladi» deb yozdi, whisper turbo esa nutqni inglizchaga burib
takrorladi. Shu sabab bu yerda faqat sinalgan modellar. Umumiy Oisha
sozlamalari oʻzgarmaydi.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from src.services.utils.free_ai_router import FreeAIProviderRouter
from src.settings import settings

TEXT_PROVIDERS = ("groq", "gemini")


class _InstagramSettings:
    GROQ_TEXT_MODEL = "openai/gpt-oss-120b"
    GROQ_WHISPER_MODEL = "whisper-large-v3"

    def __getattr__(self, name: str) -> Any:
        return getattr(settings, name)


@lru_cache(maxsize=1)
def get_instagram_router() -> FreeAIProviderRouter:
    return FreeAIProviderRouter(_InstagramSettings())
