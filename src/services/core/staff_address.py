"""Display names for staff-facing messages, without touching account handles."""
import re

_RAYXON_ADDRESS = re.compile(
    r"(?<![\w@/])(?:ray[xh]on" r"jon|\u0440\u0430\u0439\u0445\u043e\u043d\u0436\u043e\u043d)(?![\w@/])",
    re.IGNORECASE,
)


def normalize_staff_address(text: str) -> str:
    """Keep the staff member's chosen short name in generated messages."""
    return _RAYXON_ADDRESS.sub("Rayxon", text)
