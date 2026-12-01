"""RepeatWorkNotifier: takroriy ishlarni topib, jamoa guruhiga taklif yuboradi.

Qoidalar:
- Faqat oxirgi ``window_days`` (7) kun ichidagi yozuvlar hisoblanadi.
- ``min_count`` (4) va undan koʻp takrorlansa ("3 martadan koʻp") takroriy ish.
- Faqat taklif: hech narsa avtomatik yoqilmaydi.
- Bitta naqsh uchun taklif bir martadan ortiq yuborilmaydi (DB dedup).
- 23:00–07:00 (Toshkent) oraligʻida xabar yuborilmaydi.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

import structlog

from src.services.core.systematizer.detector import PatternDetector
from src.services.core.systematizer.models import DetectedPattern
from src.time_utils import get_local_now, is_quiet_hours

logger = structlog.get_logger()

# naqsh kaliti -> (avtomatlashtirish, yetishmayotgan narsalar, 1 marta uchun daqiqa)
REQUIREMENTS: Dict[str, Tuple[str, List[str], int]] = {
    "pricing_inquiry": ("Narx soʻrovlariga AI avto-javob", ["Tasdiqlangan narxlar roʻyxati (PDF yoki Sheets)"], 5),
    "portfolio_request": ("Portfolio havolasini avto-yuborish", ["Portfolio havolasi (Behance yoki Drive)"], 4),
    "service_catalog": ("Xizmatlar katalogi bilan avto-javob", ["Xizmatlar katalogi matni"], 5),
    "timeline_inquiry": ("Muddat boʻyicha shablon javob", ["Xizmatlar boʻyicha standart muddatlar"], 4),
    "commercial_proposal": ("KP shablonini avto-toʻldirish", ["KP shabloni (Google Docs ID)", "AmoCRMʼda xizmat turi maydoni"], 30),
    "contract_and_invoice": ("Shartnoma va hisob-fakturani avto-yaratish", ["Shartnoma shabloni", "Rekvizitlar"], 20),
    "briefing_intake": ("Brief anketasini bot orqali yigʻish", ["Brief savollari roʻyxati", "Yangi bot buyrugʻi /brief"], 15),
    "design_revisions": ("Tuzatishlar uchun vazifa shabloni", ["Airtableʼda Tuzatishlar jadvali"], 10),
    "price_objection": ("Qimmatlik eʼtiroziga tayyor skript", ["Tasdiqlangan chegirma siyosati"], 10),
    "stagnant_thinking": ("Oʻylab koʻraman deganlarga avto follow-up", ["Follow-up matni", "AmoCRMʼda follow-up sanasi maydoni"], 5),
    "no_contact": ("Javob bermagan lidlarga avto-eslatma", ["SMS Gateway ruxsati"], 5),
}
DEFAULT_REQ = ("Make.com scenariy yoki yangi bot buyrugʻi", ["Jarayon tavsifi (kim, qayerdan, qayerga)"], 10)

SendFn = Callable[[str], Awaitable[Any]]


def _pattern_key(pattern_id: str) -> str:
    # "pat_msg_pricing_inquiry_ab12cd34" -> "pricing_inquiry"
    parts = pattern_id.split("_", 2)
    return parts[2].rsplit("_", 1)[0] if len(parts) == 3 else pattern_id


def _parse_ts(value: Any) -> Optional[dt.datetime]:
    if isinstance(value, dt.datetime):
        ts = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        return dt.datetime.fromtimestamp(value, tz=dt.timezone.utc)
    elif isinstance(value, str) and value:
        try:
            ts = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=dt.timezone.utc)


def format_proposal(pattern: DetectedPattern, window_days: int) -> str:
    automation, missing, minutes = REQUIREMENTS.get(_pattern_key(pattern.pattern_id), DEFAULT_REQ)
    weekly_min = minutes * pattern.frequency * 7 // max(window_days, 1)
    saved = f"~{weekly_min / 60:.1f} soat" if weekly_min >= 60 else f"~{weekly_min} daqiqa"
    return (
        f"🔁 Takroriy ish topildi: {pattern.title} ({window_days} kunda {pattern.frequency} marta)\n"
        f"Avtomatlashtirish: {automation}\n"
        f"Dasturchiga yetishmayapti: {', '.join(missing)}\n"
        f"Tejaydi: haftasiga {saved}\n\n"
        "ℹ️ Bu faqat taklif. Oisha hech narsani oʻzi yoqmaydi."
    )


class RepeatWorkNotifier:
    def __init__(
        self,
        db: Any,
        send_fn: SendFn,
        *,
        window_days: int = 7,
        min_count: int = 4,
        now_fn: Callable[[], dt.datetime] = get_local_now,
    ) -> None:
        self.db = db
        self.send_fn = send_fn
        self.window_days = window_days
        self.detector = PatternDetector(min_frequency_threshold=min_count)
        self.now_fn = now_fn

    def _recent(self, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cutoff = self.now_fn() - dt.timedelta(days=self.window_days)
        out = []
        for item in items or []:
            ts = _parse_ts(item.get("created_at"))
            if ts is not None and ts >= cutoff:
                out.append(item)
        return out

    async def _commit(self) -> None:
        commit = getattr(self.db, "commit", None)
        if commit is not None:
            await commit()

    async def _ensure_table(self) -> None:
        await self.db.execute(
            "CREATE TABLE IF NOT EXISTS systematizer_sent ("
            "pattern_id TEXT PRIMARY KEY, sent_at TEXT NOT NULL)"
        )
        await self._commit()

    async def _claim(self, pattern_id: str) -> bool:
        """Atomik egallash: INSERT OR IGNORE + oʻz tokenimizni tekshirish (ikki jarayon bir xil yubormaydi)."""
        token = f"{self.now_fn().isoformat()}#{uuid.uuid4().hex}"
        await self.db.execute(
            "INSERT OR IGNORE INTO systematizer_sent (pattern_id, sent_at) VALUES (?, ?)",
            [pattern_id, token],
        )
        await self._commit()
        rows = await self.db.execute(
            "SELECT sent_at FROM systematizer_sent WHERE pattern_id = ?", [pattern_id]
        )
        return bool(rows) and rows[0][0] == token

    async def _release(self, pattern_id: str) -> None:
        await self.db.execute("DELETE FROM systematizer_sent WHERE pattern_id = ?", [pattern_id])
        await self._commit()

    async def run(
        self,
        messages: Iterable[Dict[str, Any]] = (),
        tasks: Iterable[Dict[str, Any]] = (),
    ) -> List[str]:
        """Takliflarni yuboradi va yuborilgan matnlarni qaytaradi."""
        if is_quiet_hours(self.now_fn()):
            logger.info("systematizer.notifier.quiet_hours_skip")
            return []

        patterns = self.detector.detect_message_patterns(self._recent(messages))
        patterns += self.detector.detect_task_patterns(self._recent(tasks))
        if not patterns:
            return []

        await self._ensure_table()
        sent: List[str] = []
        for pattern in patterns:
            if not await self._claim(pattern.pattern_id):
                continue  # allaqachon yuborilgan yoki boshqa jarayon olgan
            text = format_proposal(pattern, self.window_days)
            try:
                await self.send_fn(text)
            except Exception as exc:  # yuborilmasa, claim boʻshatiladi — keyingi safar qayta urinadi
                logger.warning("systematizer.notifier.send_failed", error=str(exc))
                await self._release(pattern.pattern_id)
                continue
            sent.append(text)
        return sent
