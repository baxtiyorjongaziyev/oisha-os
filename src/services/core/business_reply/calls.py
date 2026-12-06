"""AmoCRM qoʻngʻiroq zapislari va transkripsiyalarini yigʻish hamda joyida eshitib matnga oʻgirish.

Avval bazadagi `call_analyses` va amoCRM izohlaridagi mavjud tahlil/transkriptlar olinadi.
Agar amoCRM bitimi yoki kontaktida hali transkripsiya qilinmagan audio zapis (`call_in` /
`call_out` / ovozli yozuv) boʻlsa, oxirgi suhbatlar yuklab olinib, STT orqali matnga oʻgiriladi.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

MAX_DB_CALLS = 5
MAX_LIVE_TRANSCRIPTS = 2
MIN_CALL_SECONDS = 5
TRANSCRIBE_TIMEOUT = 35.0
_CACHE_MAX = 128
_TRANSCRIPT_CACHE: "OrderedDict[str, str]" = OrderedDict()


def _digits(phone: str) -> str:
    return re.sub(r"\D+", "", str(phone or ""))


def _fmt_time(value: Any) -> str:
    if isinstance(value, (int, float)) and value > 0:
        value = datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, datetime):
        from src.time_utils import get_local_now

        return value.astimezone(get_local_now().tzinfo).strftime("%d.%m %H:%M")
    return str(value or "")[:16]


def _remember_transcript(key: str, transcript: str) -> None:
    if not key or not transcript:
        return
    _TRANSCRIPT_CACHE[key] = transcript
    _TRANSCRIPT_CACHE.move_to_end(key)
    while len(_TRANSCRIPT_CACHE) > _CACHE_MAX:
        _TRANSCRIPT_CACHE.popitem(last=False)


async def _query_db_calls(
    db: Any, lead_ids: List[int], phone_tail: str
) -> Tuple[List[str], Set[str], Set[str]]:
    """Bazadagi `call_analyses` jadvalidan qoʻngʻiroq xulosalari va transkriptlarni oʻqish."""
    from src.services.api_server.helpers import _maybe_await

    if db is None or not (lead_ids or phone_tail):
        return [], set(), set()
    ids = ([int(x) for x in lead_ids if int(x or 0) > 0] + [0, 0, 0, 0])[:4]
    sql = (
        "SELECT call_id, audio_url, analyzed_at, summary, outcome, next_steps, transcript "
        "FROM call_analyses "
        "WHERE lead_id IN (?, ?, ?, ?) OR (? != '' AND caller_phone LIKE ?) "
        "ORDER BY analyzed_at DESC LIMIT ?"
    )
    conn = await _maybe_await(db.get_connection())
    cursor = await _maybe_await(conn.execute(sql, (*ids, phone_tail, f"%{phone_tail}", MAX_DB_CALLS)))
    fetched = await _maybe_await(cursor.fetchall()) or []
    rows: List[str] = []
    seen_ids: Set[str] = set()
    seen_urls: Set[str] = set()
    for item in fetched:
        call_id, audio_url, when, summary, outcome, next_steps, transcript = _unpack_db_row(item)
        if call_id:
            seen_ids.add(call_id)
        if audio_url:
            seen_urls.add(audio_url)
        rows.append(
            f"[{str(when or '')[:16]}] xulosa: {str(summary or '')[:500]}; "
            f"natija: {outcome or '-'}; keyingi qadam: {next_steps or '-'}"
        )
        if transcript:
            rows.append(f"transkript: {str(transcript)[:1800]}")
    return rows, seen_ids, seen_urls


def _unpack_db_row(item: Any) -> Tuple[str, str, Any, Any, Any, Any, Any]:
    if isinstance(item, dict):
        return (
            str(item.get("call_id") or ""),
            str(item.get("audio_url") or ""),
            item.get("analyzed_at"),
            item.get("summary"),
            item.get("outcome"),
            item.get("next_steps"),
            item.get("transcript"),
        )
    seq = list(item)
    if len(seq) == 5:
        when, summary, outcome, next_steps, transcript = seq
        return "", "", when, summary, outcome, next_steps, transcript
    call_id, audio_url, when, summary, outcome, next_steps, transcript = (seq + [None] * 7)[:7]
    return str(call_id or ""), str(audio_url or ""), when, summary, outcome, next_steps, transcript


def _extract_crm_analysis_notes(notes: List[Dict[str, Any]]) -> List[str]:
    """AmoCRM izohlarida saqlangan AI tahlil yoki transkript matnlarini ajratib olish."""
    out: List[str] = []
    markers = ("ai call analysis", "transkript", "qoʻngʻiroq tahlili", "xulosa:")
    for note in notes:
        params = note.get("params") or {}
        text = str(params.get("text") or note.get("text") or "").strip()
        if not text:
            continue
        low = text.lower().replace("\u0027", "\u02bb")
        if any(m in low for m in markers):
            when = _fmt_time(int(note.get("created_at") or 0)) if note.get("created_at") else ""
            out.append(f"[{when}] CRM qoʻngʻiroq qaydi: {text[:1500]}")
        if len(out) >= 3:
            break
    return out


def _collect_uncached_recordings(
    analyzer: Any,
    notes: List[Dict[str, Any]],
    lead_id: int,
    seen_ids: Set[str],
    seen_urls: Set[str],
) -> List[Tuple[int, str, str, int, str, str]]:
    """Hali transkripti yoʻq boʻlgan eng yangi qoʻngʻiroq audio yozuvlarini topish."""
    sorted_notes = sorted(notes, key=lambda n: int(n.get("created_at") or 0), reverse=True)
    candidates: List[Tuple[int, str, str, int, str, str]] = []
    for note in sorted_notes:
        if not analyzer._looks_like_call_note(note):
            continue
        params = note.get("params") or {}
        audio_url = analyzer._find_audio_url(note) or analyzer._find_audio_url(params)
        if not audio_url or audio_url in seen_urls:
            continue
        duration = analyzer._extract_call_duration_seconds(note)
        note_type = str(note.get("note_type") or "").lower()
        if note_type in ("call_in", "call_out", "10", "11") and duration < MIN_CALL_SECONDS:
            continue
        call_id = analyzer._extract_call_id(note, lead_id or int(note.get("entity_id") or 0), audio_url)
        if call_id in seen_ids:
            continue
        seen_ids.add(call_id)
        seen_urls.add(audio_url)
        direction = "kiruvchi" if note_type in ("call_in", "10") else "chiquvchi"
        created = int(note.get("created_at") or 0)
        phone = analyzer._extract_phone_from_note(note)
        candidates.append((created, call_id, audio_url, duration, direction, phone))
        if len(candidates) >= MAX_LIVE_TRANSCRIPTS:
            break
    return candidates


async def _transcribe_one(
    analyzer: Any,
    *,
    created_at: int,
    call_id: str,
    audio_url: str,
    duration: int,
    direction: str,
    phone: str,
    lead_id: int,
) -> Optional[str]:
    cached = _TRANSCRIPT_CACHE.get(call_id) or _TRANSCRIPT_CACHE.get(audio_url)
    when = _fmt_time(created_at) if created_at else ""
    header = f"[{when}] amoCRM zapis ({direction}, {duration} s)"
    if cached:
        return f"{header} transkript:\n{cached[:1800]}"

    fetched = await analyzer._fetch_audio_bytes(audio_url)
    if not fetched:
        return None
    audio_bytes, mime_type = fetched
    if (len(audio_bytes) / (1024 * 1024)) > float(getattr(analyzer, "max_audio_mb", 19) or 19):
        return None

    transcript = await analyzer._transcribe_inline(audio_bytes, mime_type, caller_phone=phone)
    if not transcript:
        transcript = await analyzer._transcribe_openai(audio_bytes, mime_type)
    if not transcript and getattr(analyzer, "free_ai_router", None) is not None:
        stt_res = await analyzer.free_ai_router.transcribe_audio(audio_bytes, mime_type)
        transcript = (stt_res.text if stt_res else "") or None
    if not transcript:
        return None

    clean = transcript.strip()
    _remember_transcript(call_id, clean)
    _remember_transcript(audio_url, clean)
    await _persist_transcript_quietly(analyzer, call_id, lead_id, audio_url, phone, duration, clean)
    return f"{header} transkript:\n{clean[:1800]}"


async def _persist_transcript_quietly(
    analyzer: Any, call_id: str, lead_id: int, audio_url: str, phone: str, duration: int, transcript: str
) -> None:
    if getattr(analyzer, "db", None) is None or not hasattr(analyzer, "_log_call_analysis"):
        return
    try:
        await analyzer._log_call_analysis(
            call_id=call_id, lead_id=int(lead_id or 0), category="auto_context",
            summary=transcript[:300], client_mood="neutral", next_steps="",
            transcript=transcript, audio_url=audio_url, caller_phone=phone,
            task_id=None, analysis={"summary": transcript[:300]}, duration_seconds=duration,
        )
    except Exception as exc:
        logger.debug("[BIZ-CALLS] transkript bazaga yozilmadi: %s", type(exc).__name__)


async def load_call_context(
    *,
    db: Any,
    amo: Any,
    phone: str,
    lead_ids: List[int],
    crm_notes: List[Dict[str, Any]],
) -> List[str]:
    """Bazadagi va amoCRM dagi barcha qoʻngʻiroq zapis/transkriptlarini yigʻish."""
    tail = _digits(phone)[-9:]
    rows: List[str] = []
    seen_ids: Set[str] = set()
    seen_urls: Set[str] = set()

    try:
        db_rows, seen_ids, seen_urls = await _query_db_calls(db, lead_ids, tail)
        rows.extend(db_rows)
    except Exception as exc:
        logger.info("[BIZ-CALLS] call_analyses oʻqilmadi: %s", type(exc).__name__)

    if not rows and crm_notes:
        rows.extend(_extract_crm_analysis_notes(crm_notes))

    if amo is None or not crm_notes:
        return rows

    try:
        from src.services.core.call_analyzer import CallAnalyzer

        analyzer = CallAnalyzer(amocrm=amo, db=db)
        if phone and analyzer._is_excluded_phone(phone):
            return rows
        primary_lead = int(lead_ids[0]) if lead_ids else 0
        uncached = _collect_uncached_recordings(analyzer, crm_notes, primary_lead, seen_ids, seen_urls)
        for created, call_id, audio_url, duration, direction, note_phone in uncached:
            line = await asyncio.wait_for(
                _transcribe_one(
                    analyzer, created_at=created, call_id=call_id, audio_url=audio_url,
                    duration=duration, direction=direction, phone=phone or note_phone, lead_id=primary_lead,
                ),
                timeout=TRANSCRIBE_TIMEOUT,
            )
            if line:
                rows.insert(0, line)
    except Exception as exc:
        logger.info("[BIZ-CALLS] amoCRM zapis transkripsiyasi oʻtkazildi: %s", type(exc).__name__)

    return rows
