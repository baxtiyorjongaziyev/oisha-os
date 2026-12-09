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
from src.services.core.crm.parallel.runtime import get_remote, get_store  # noqa: E402


async def _run(kinds):
    return await reconcile.reconcile(await get_store(), get_remote(), kinds=kinds)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--kinds", default=",".join(reconcile.KINDS))
    args = parser.parse_args()
    kinds = [k for k in args.kinds.split(",") if k in reconcile.KINDS]
    if not kinds:
        print("Notoʻgʻri --kinds. Ruxsat: " + ",".join(reconcile.KINDS))
        return 2
    report = asyncio.run(_run(kinds))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print(reconcile.format_uz(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
