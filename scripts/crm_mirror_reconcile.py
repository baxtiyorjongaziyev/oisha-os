"""amoCRM va Oisha CRM nusxasi farqi (faqat oʻqiydi).

Ishlatish (serverda, Oisha .env bilan):
  python scripts/crm_mirror_reconcile.py            # oʻzbekcha qisqa hisobot
  python scripts/crm_mirror_reconcile.py --json     # toʻliq JSON
  python scripts/crm_mirror_reconcile.py --kinds leads,contacts

Hech narsa yozmaydi. Chiqish kodi: 0 — farq yoʻq, 1 — farq bor yoki amoCRM
toʻliq oʻqilmadi.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.core.crm.parallel import reconcile  # noqa: E402


async def _run(kinds):
    # Store.init() jadval yaratadi; hisobot faqat oʻqishi uchun uni chaqirmaymiz.
    from src.database_pool import db_pool
    from src.services.core.crm.parallel.runtime import get_remote
    from src.services.core.crm.parallel.store import Store

    store = Store(db_pool)
    tables = await store.sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='parallel_crm_entities'")
    if not tables:
        return {"ok": False, "error": "mirror_not_initialized", "kinds": {}}
    return await reconcile.reconcile(store, get_remote(), kinds=kinds)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--kinds", default=",".join(reconcile.KINDS))
    args = parser.parse_args()
    try:
        kinds = reconcile.validate_kinds(k.strip() for k in args.kinds.split(","))
    except ValueError:
        print("Notoʻgʻri --kinds. Ruxsat: " + ",".join(reconcile.KINDS))
        return 2
    try:
        report = asyncio.run(_run(kinds))
    except Exception as exc:  # amoCRM ulanmagan, baza yoʻq va h.k.
        report = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:200], "kinds": {}}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print(reconcile.format_uz(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
