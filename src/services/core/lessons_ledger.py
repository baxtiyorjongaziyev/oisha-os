"""
Evidence-backed lesson ledger (inspired by google-research/harness2).

Every lesson must cite evidence (PR, CI run, commit, log path). A lesson is
"proposed" on first sighting and becomes "adopted" only once a second,
distinct piece of evidence confirms it. Adopted lessons are rendered into
.agents/LESSONS.md, which agents read before starting work.

Usage:
  python scripts/harness/lessons.py add --scope crm --rule "..." --evidence "PR#123"
  python scripts/harness/lessons.py list [--scope crm] [--status adopted]
  python scripts/harness/lessons.py render
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / ".agents" / "lessons.jsonl"
RUNTIME_LEDGER = ROOT / "data" / "lessons.jsonl"
RENDERED = ROOT / ".agents" / "LESSONS.md"
ADOPT_THRESHOLD = 2
BOTS = ("oisha", "amina", "mrjon")
SHARED = "shared"  # scope every assistant reads
_lock = threading.Lock()
SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{20,}|\d{8,10}:[A-Za-z0-9_-]{30,}|1[A-Za-z0-9_-]{300,})"
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def lesson_id(scope: str, rule: str) -> str:
    norm = re.sub(r"\s+", " ", f"{scope.strip().lower()}|{rule.strip().lower()}")
    return hashlib.sha256(norm.encode()).hexdigest()[:10]


def load(path: Path = LEDGER) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def save(items: list[dict], path: Path = LEDGER) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items),
        encoding="utf-8",
    )


def add(items: list[dict], scope: str, rule: str, evidence: str, key: str | None = None,
        source: str | None = None) -> dict:
    if not evidence.strip():
        raise ValueError("evidence is required")
    if SECRET_RE.search(rule) or SECRET_RE.search(evidence):
        raise ValueError("looks like a secret; refusing to store")
    lid = key or lesson_id(scope, rule)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    item = next((i for i in items if i["id"] == lid), None)
    if item is None:
        item = {"id": lid, "scope": scope.strip().lower(), "rule": rule.strip(),
                "evidence": [], "status": "proposed", "created": now}
        items.append(item)
    if _norm(item["rule"]) != _norm(rule):
        # Same key, different rule (e.g. OishaBrain proposes a new fix for the same
        # failure): earlier evidence confirmed the old rule, not this one.
        item.update(rule=rule.strip(), evidence=[], sources=[], status="proposed")
    if source and source not in item.setdefault("sources", []):
        item["sources"].append(source)
    if evidence not in item["evidence"]:
        item["evidence"].append(evidence)
    item["updated"] = now
    if len(item["evidence"]) >= ADOPT_THRESHOLD:
        item["status"] = "adopted"
    return item


def record(scope: str, rule: str, evidence: str, *, source: str | None = None,
           key: str | None = None, path: Path | None = None) -> dict:
    """Thread-safe load + add + save on the shared runtime ledger. Returns a copy with
    `newly_adopted` set when this call moved the lesson to adopted."""
    path = path or RUNTIME_LEDGER
    with _lock:
        items = load(path)
        lid = key or lesson_id(scope, rule)
        before = next((i["status"] for i in items if i["id"] == lid), None)
        item = add(items, scope, rule, evidence, key=key, source=source)
        save(items, path)
    return {**item, "newly_adopted": before != "adopted" and item["status"] == "adopted"}


def adopted_rules(path: Path | None = None, scope: str | None = None, limit: int = 10,
                  scopes: tuple[str, ...] | None = None) -> list[str]:
    """Adopted rules for prompt injection. Never raises.
    `scope` filters one scope; `scopes` filters several (e.g. ("shared", "mrjon"))."""
    try:
        items = load(path or RUNTIME_LEDGER)
    except Exception:
        return []
    wanted = {s.lower() for s in scopes} if scopes else ({scope.lower()} if scope else None)
    rules = [i["rule"] for i in items
             if i.get("status") == "adopted" and (wanted is None or i.get("scope") in wanted)]
    return rules[-limit:]


def prompt_block(bot: str, path: Path | None = None) -> str:
    """Shared + bot-specific adopted lessons, ready to append to a system prompt."""
    rules = adopted_rules(path, scopes=(SHARED, bot))
    if not rules:
        return ""
    return "\n\n## Tasdiqlangan saboqlar (jamoa tajribasi)\n" + "\n".join(f"- {r}" for r in rules)


def ledger_mtime(path: Path | None = None) -> float | None:
    try:
        return (path or RUNTIME_LEDGER).stat().st_mtime
    except OSError:
        return None


def render(items: list[dict]) -> str:
    adopted = sorted((i for i in items if i["status"] == "adopted"), key=lambda i: (i["scope"], i["id"]))
    out = ["# Adopted Lessons", "",
           "> Auto-generated by `scripts/harness/lessons.py render`. Do not edit by hand.", ""]
    scope = None
    for i in adopted:
        if i["scope"] != scope:
            scope = i["scope"]
            out += [f"## {scope}", ""]
        out.append(f"- {i['rule']} _(evidence: {', '.join(i['evidence'])})_")
    if not adopted:
        out.append("_No adopted lessons yet._")
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--scope", required=True)
    a.add_argument("--rule", required=True)
    a.add_argument("--evidence", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--scope")
    ls.add_argument("--status", choices=["proposed", "adopted"])
    sub.add_parser("render")
    args = p.parse_args(argv)

    items = load()
    if args.cmd == "add":
        try:
            item = add(items, args.scope, args.rule, args.evidence)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        save(items)
        RENDERED.write_text(render(items), encoding="utf-8")
        print(f"{item['id']} [{item['status']}] evidence={len(item['evidence'])}")
    elif args.cmd == "list":
        for i in items:
            if (args.scope and i["scope"] != args.scope.lower()) or (args.status and i["status"] != args.status):
                continue
            print(f"{i['id']} [{i['status']}] ({i['scope']}) {i['rule']}")
    else:
        RENDERED.write_text(render(items), encoding="utf-8")
        print(f"wrote {RENDERED.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
