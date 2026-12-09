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

import time
from typing import Any

KINDS = ("pipelines", "users", "leads", "contacts", "tasks")
LABELS = {
    "pipelines": "Voronkalar",
    "users": "Xodimlar",
    "leads": "Bitimlar",
    "contacts": "Kontaktlar",
    "tasks": "Vazifalar",
}
SAMPLE = 20


def _stamp(item: Any) -> int:
    value = item.get("updated_at") if isinstance(item, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


async def remote_index(remote, kind: str, *, max_pages: int = 400,
                       clock=time.time) -> tuple[dict[int, int], bool]:
    """amoCRMʼdagi barcha yozuvlar: ``{id: updated_at}`` va toʻliq oʻqildimi."""
    index: dict[int, int] = {}
    end = int(clock())
    for page in range(1, max_pages + 1):
        rows, more = await remote.page(kind, page, 0, end)
        for item in rows:
            if isinstance(item, dict) and isinstance(item.get("id"), int):
                index[item["id"]] = _stamp(item)
        if not more:
            return index, True
        if not rows:
            return index, False
    return index, False


async def mirror_index(store, kind: str) -> dict[int, int]:
    rows = await store.sql(
        """SELECT id, json_extract(payload,'$.updated_at') AS u
        FROM parallel_crm_entities WHERE kind=?""", [kind],
    )
    return {row["id"]: row["u"] if isinstance(row["u"], int) else 0 for row in rows}


def compare(source: dict[int, int], mirror: dict[int, int]) -> dict[str, Any]:
    missing = sorted(set(source) - set(mirror))
    extra = sorted(set(mirror) - set(source))
    stale = sorted(i for i in set(source) & set(mirror) if mirror[i] < source[i])
    return {
        "source": len(source), "mirror": len(mirror),
        "missing": len(missing), "stale": len(stale), "extra": len(extra),
        "missing_ids": missing[:SAMPLE], "stale_ids": stale[:SAMPLE],
        "extra_ids": extra[:SAMPLE],
    }


async def reconcile(store, remote, *, kinds=KINDS, max_pages: int = 400,
                    clock=time.time) -> dict[str, Any]:
    result: dict[str, Any] = {"checked_at": int(clock()), "kinds": {}}
    for kind in kinds:
        try:
            source, complete = await remote_index(remote, kind, max_pages=max_pages,
                                                  clock=clock)
        except Exception as exc:
            result["kinds"][kind] = {"error": type(exc).__name__, "complete": False}
            continue
        row = compare(source, await mirror_index(store, kind))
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
    for kind, row in report["kinds"].items():
        label = LABELS.get(kind, kind)
        if "error" in row:
            lines.append(f"• {label}: amoCRMʼdan oʻqib boʻlmadi ({row['error']})")
            continue
        text = (f"• {label}: amoCRM {row['source']}, Oisha {row['mirror']}; "
                f"yoʻq {row['missing']}, eski {row['stale']}, ortiqcha {row['extra']}")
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
