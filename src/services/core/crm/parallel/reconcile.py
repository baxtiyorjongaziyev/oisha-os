"""amoCRM va Oisha nusxasi (parallel_crm_entities) orasidagi farq hisoboti.

Faqat oʻqiydi: amoCRMʼga ham, nusxaga ham hech narsa yozmaydi. Har bir tur
uchun amoCRMʼdagi barcha ID va ``updated_at`` qiymatlari nusxa bilan
solishtiriladi:

- ``missing`` — amoCRMʼda bor, nusxada yoʻq;
- ``stale`` — nusxadagi yozuv amoCRMʼdagidan eski;
- ``extra`` — nusxada bor, amoCRMʼda yoʻq (oʻchirilgan yoki koʻchirilgan).

Hammasi 0 boʻlsa va amoCRM toʻliq oʻqilgan boʻlsa — nusxa ishonchli.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

import requests

from .remote import CONTACT_OVERLAP_SECONDS, RemoteUnavailable

KINDS = ("pipelines", "users", "leads", "contacts", "tasks", "companies", "notes")
LABELS = {
    "pipelines": "Voronkalar",
    "users": "Xodimlar",
    "leads": "Bitimlar",
    "contacts": "Kontaktlar",
    "tasks": "Vazifalar",
    "companies": "Kompaniyalar",
    "notes": "Izoh va qoʻngʻiroqlar",
}
SAMPLE = 20


class IncompleteScan(RuntimeError):
    """amoCRM javobi kutilgan shaklda emas: natijaga ishonib boʻlmaydi."""


def _stamp(item: dict) -> int:
    value = item.get("updated_at")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _digest(item: dict) -> str:
    raw = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _entry(item: Any) -> tuple[int, int, str]:
    if not isinstance(item, dict):
        raise IncompleteScan("invalid_row")
    entity_id = item.get("id")
    if not isinstance(entity_id, int) or isinstance(entity_id, bool) or entity_id <= 0:
        raise IncompleteScan("invalid_id")
    return entity_id, _stamp(item), _digest(item)


TRANSIENT_ERRORS = {"amocrm_http_500", "amocrm_http_502", "amocrm_http_503", "amocrm_http_504",
              "network_timeout", "network_connection"}
SAFE_REMOTE_ERRORS = TRANSIENT_ERRORS | {"amocrm_http_401", "amocrm_http_403", "amocrm_http_429",
                             "amocrm_invalid_collection", "amocrm_invalid_response"}


def error_code(exc: Exception) -> str:
    """Keep response bodies, credentials and request URLs out of diagnostics."""
    if isinstance(exc, RemoteUnavailable):
        if str(exc) in SAFE_REMOTE_ERRORS:
            return str(exc)
        if str(exc) == "amocrm_request_failed":
            cause = exc.__cause__
            if isinstance(cause, requests.Timeout):
                return "network_timeout"
            if isinstance(cause, requests.ConnectionError) and not isinstance(cause, requests.exceptions.SSLError):
                return "network_connection"
    return type(exc).__name__


async def remote_index(remote, kind: str, *, max_pages: int = 400,
                       clock=time.time) -> tuple[dict[int, tuple[int, str]], bool]:
    """amoCRMʼdagi barcha yozuvlar: ``{id: (updated_at, digest)}`` va toʻliq oʻqildimi.

    Shakli notoʻgʻri qator jim tashlab yuborilmaydi: ``IncompleteScan``.
    """
    index: dict[int, tuple[int, str]] = {}
    end = int(clock())
    retried = False
    for page in range(1, max_pages + 1):
        try:
            rows, more = await remote.page(kind, page, 0, end)
        except RemoteUnavailable as exc:
            # One extra GET per collection, keeping the original scan boundary.
            if retried or error_code(exc) not in TRANSIENT_ERRORS:
                raise
            retried = True
            await asyncio.sleep(1)
            rows, more = await remote.page(kind, page, 0, end)
        if not isinstance(rows, list):
            raise IncompleteScan("invalid_collection")
        for item in rows:
            entity_id, stamp, digest = _entry(item)
            index[entity_id] = (stamp, digest)
        if not more:
            return index, True
        if not rows:
            return index, False
    return index, False


async def mirror_index(store, kind: str) -> dict[int, tuple[int, str]]:
    rows = await store.sql(
        "SELECT id, payload FROM parallel_crm_entities WHERE kind=? "
        "AND COALESCE(json_extract(payload,'$.is_deleted'),0)=0", [kind],
    )
    index = {}
    for row in rows:
        item = json.loads(row["payload"])
        index[row["id"]] = (_stamp(item), _digest(item))
    return index


def _is_stale(source: tuple[int, str], mirror: tuple[int, str]) -> bool:
    if mirror[0] < source[0]:
        return True
    # updated_at yoʻq turlarda (xodim, voronka) yoki teng boʻlsa ham
    # vaqt belgisiz yozuvni mazmuni boʻyicha tekshiramiz.
    return source[0] == 0 and mirror[1] != source[1]


def compare(source: dict, mirror: dict, *, cursor: int | None = None) -> dict[str, Any]:
    missing = sorted(set(source) - set(mirror))
    extra = sorted(set(mirror) - set(source))
    stale = sorted(i for i in set(source) & set(mirror) if _is_stale(source[i], mirror[i]))
    result = {
        "source": len(source), "mirror": len(mirror),
        "missing": len(missing), "stale": len(stale), "extra": len(extra),
        "missing_ids": missing[:SAMPLE], "stale_ids": stale[:SAMPLE],
        "extra_ids": extra[:SAMPLE],
    }
    if cursor is not None and stale:
        result["stale_after_cursor"] = sum(source[i][0] > cursor for i in stale)
    return result


def validate_kinds(kinds) -> list[str]:
    kinds = list(kinds)
    unknown = [k for k in kinds if k not in KINDS]
    if not kinds or unknown:
        raise ValueError("unknown_kinds: " + ",".join(unknown) if unknown else "empty_kinds")
    return kinds


async def check_account(store, remote) -> str | None:
    """Nusxa aynan shu amoCRM hisobidan olinganini tekshirish."""
    bound = await store.meta("account")
    if not bound:
        return None
    account = await remote.account()
    if account.get("id") != bound.get("id"):
        return "account_mismatch"
    return None


async def reconcile(store, remote, *, kinds=KINDS, max_pages: int = 400,
                    clock=time.time) -> dict[str, Any]:
    kinds = validate_kinds(kinds)
    result: dict[str, Any] = {"checked_at": int(clock()), "kinds": {}}
    problem = await check_account(store, remote)
    if problem:
        result.update(ok=False, error=problem, last_sync=await store.meta("sync"))
        return result
    for kind in kinds:
        try:
            source, complete = await remote_index(remote, kind, max_pages=max_pages,
                                                  clock=clock)
        except Exception as exc:
            result["kinds"][kind] = {"error": error_code(exc), "complete": False}
            continue
        mirror = await mirror_index(store, kind)
        cursor = None
        if complete and kind in ("leads", "contacts"):
            checkpoint = await store.meta("cursor_" + kind)
            if type(checkpoint) is int and 0 < checkpoint <= result["checked_at"]:
                cursor = checkpoint
        row = compare(source, mirror, cursor=cursor)
        if kind == "contacts" and row["missing"] and cursor is not None:
            cutoff = cursor - CONTACT_OVERLAP_SECONDS
            stamps = [source[key][0] for key in source.keys() - mirror.keys()]
            row["outside_replay"] = sum(0 < stamp < cutoff for stamp in stamps)
            row["unknown_time"] = sum(stamp <= 0 for stamp in stamps)
        # amoCRM boʻsh javob berdi, lekin nusxada yozuv bor: bu "0 ta" emas,
        # oʻqib boʻlmagan holat.
        if not source and row["mirror"]:
            complete = False
            row["empty_source"] = True
        row["complete"] = complete
        result["kinds"][kind] = row
    result["ok"] = all(
        r.get("complete") and not (r.get("missing") or r.get("stale") or r.get("extra"))
        for r in result["kinds"].values()
    )
    sync = await store.meta("sync")
    result["last_sync"] = sync
    return result


def format_uz(report: dict[str, Any]) -> str:
    lines = ["amoCRM va Oisha nusxasi farqi"]
    if report.get("error") == "account_mismatch":
        lines.append("Nusxa boshqa amoCRM hisobidan olingan. Solishtirilmadi ❗")
        return "\n".join(lines)
    if report.get("error"):
        lines.append(f"Tekshirib boʻlmadi: {report['error']} ❗")
        return "\n".join(lines)
    for kind, row in report["kinds"].items():
        label = LABELS.get(kind, kind)
        if "error" in row:
            lines.append(f"• {label}: amoCRMʼdan oʻqib boʻlmadi ({row['error']})")
            continue
        if row.get("empty_source"):
            lines.append(f"• {label}: amoCRMʼdan oʻqib boʻlmadi (boʻsh javob), Oisha {row['mirror']}")
            continue
        text = (f"• {label}: amoCRM {row['source']}, Oisha {row['mirror']}; "
                f"yoʻq {row['missing']}, eski {row['stale']}, ortiqcha {row['extra']}")
        if "stale_after_cursor" in row:
            text += f", shundan sinxronlash boshlanganidan keyin yangilangan {row['stale_after_cursor']}"
        if row.get("outside_replay"):
            text += f", qayta tekshirish davridan oldin yangilangan {row['outside_replay']}"
        if row.get("unknown_time"):
            text += f", vaqti nomaʼlum {row['unknown_time']}"
        if not row["complete"]:
            text += " (amoCRM toʻliq oʻqilmadi)"
        lines.append(text)
    sync = report.get("last_sync") or {}
    if sync.get("checked_at"):
        lines.append(f"Oxirgi sinxron: {time.strftime('%Y-%m-%d %H:%M', time.gmtime(sync['checked_at'] + 5 * 3600))} (Toshkent), holat: {sync.get('state')}")
    else:
        lines.append("Nusxa hali bir marta ham sinxron qilinmagan.")
    lines.append("Natija: farq yoʻq ✅" if report["ok"] else "Natija: farq bor ❗")
    return "\n".join(lines)
