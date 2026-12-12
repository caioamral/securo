#!/usr/bin/env python3
"""Compare two QA snapshots (see qa_snapshot.py) and explain what moved.

    python scripts/qa_diff.py antes.json depois.json [--allow GLOB ...] [--out relatorio.md]

For every read, the numbers that changed (before, after, delta, percent), the
list items that came in or went out (matched by a stable key such as the name
or description, never by id), and the fields that appeared or disappeared.
The report is Markdown, ready to paste into a pull request.

Exit code 0 when nothing differs outside --allow, 1 otherwise, so a run with
differences always has to be looked at and either explained or fixed. An
--allow pattern (fnmatch on "<read>:<path>") marks a difference as explained;
it never hides it from the report.

Only the standard library is used, so the script runs in any checkout.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

#: Fields that name a list item, in order of preference.
KEY_FIELDS = ("key", "name", "category_name", "account_name", "description", "label", "month", "period", "date", "code", "currency", "category_id", "account_id", "id")


@dataclass
class Change:
    read: str
    path: str
    kind: str  # changed | added | removed | status
    before: Any = None
    after: Any = None

    @property
    def ref(self) -> str:
        return f"{self.read}:{self.path}"


def as_number(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str) and value.strip() and value.strip().lstrip("-").replace(".", "", 1).isdigit():
        try:
            return Decimal(value)
        except InvalidOperation:
            return None
    return None


def item_key(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    parts = [str(item[field]) for field in KEY_FIELDS if isinstance(item.get(field), (str, int)) and item.get(field) != ""]
    parts = list(dict.fromkeys(p.split(":", 1)[-1] if p.startswith("category:") else p for p in parts))
    return "|".join(parts[:2]) if parts else None


def diff_value(read: str, path: str, before: Any, after: Any, out: list[Change]) -> None:
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            sub = f"{path}.{key}" if path else key
            if key not in after:
                out.append(Change(read, sub, "removed", before[key], None))
            elif key not in before:
                out.append(Change(read, sub, "added", None, after[key]))
            else:
                diff_value(read, sub, before[key], after[key], out)
        return
    if isinstance(before, list) and isinstance(after, list):
        diff_list(read, path, before, after, out)
        return
    if before != after:
        nb, na = as_number(before), as_number(after)
        if nb is not None and na is not None and nb == na:
            return
        out.append(Change(read, path, "changed", before, after))


def keyed(items: list[Any]) -> dict[str, Any] | None:
    result: dict[str, Any] = {}
    seen: dict[str, int] = {}
    for item in items:
        key = item_key(item)
        if key is None:
            return None
        seen[key] = seen.get(key, 0) + 1
        result[key if seen[key] == 1 else f"{key}#{seen[key]}"] = item
    return result


def diff_list(read: str, path: str, before: list, after: list, out: list[Change]) -> None:
    kb, ka = keyed(before), keyed(after)
    if kb is not None and ka is not None:
        for key in sorted(set(kb) | set(ka)):
            sub = f"{path}[{key}]"
            if key not in ka:
                out.append(Change(read, sub, "removed", kb[key], None))
            elif key not in kb:
                out.append(Change(read, sub, "added", None, ka[key]))
            else:
                diff_value(read, sub, kb[key], ka[key], out)
        return
    for index in range(max(len(before), len(after))):
        sub = f"{path}[{index}]"
        if index >= len(after):
            out.append(Change(read, sub, "removed", before[index], None))
        elif index >= len(before):
            out.append(Change(read, sub, "added", None, after[index]))
        else:
            diff_value(read, sub, before[index], after[index], out)


def diff_snapshots(old: dict, new: dict) -> list[Change]:
    changes: list[Change] = []
    reads_old, reads_new = old.get("reads", {}), new.get("reads", {})
    for name in sorted(set(reads_old) | set(reads_new)):
        if name not in reads_new:
            changes.append(Change(name, "(read)", "removed", "present", None))
            continue
        if name not in reads_old:
            changes.append(Change(name, "(read)", "added", None, "present"))
            continue
        a, b = reads_old[name], reads_new[name]
        if a.get("status") != b.get("status"):
            changes.append(Change(name, "status", "status", a.get("status"), b.get("status")))
        diff_value(name, "", a.get("body"), b.get("body"), changes)
    return changes


def show(value: Any, limit: int = 60) -> str:
    if value is None:
        return "—"
    text = json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value)
    text = text.replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def delta(change: Change) -> tuple[str, str]:
    nb, na = as_number(change.before), as_number(change.after)
    if nb is None or na is None:
        return "", ""
    diff = na - nb
    percent = f"{(diff / nb * 100):+.2f}%" if nb != 0 else ""
    text = f"{diff:+f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text, percent


def render(changes: list[Change], allowed: set[int], old: dict, new: dict) -> str:
    lines = ["# Verificação de números (antes × depois)", ""]
    meta_old, meta_new = old.get("meta", {}), new.get("meta", {})
    lines.append(
        f"Cenário `{meta_new.get('scenario', '?')}`, hoje congelado em {meta_new.get('today', '?')}. "
        f"Antes: `{meta_old.get('label', '?')}`. Depois: `{meta_new.get('label', '?')}`."
    )
    lines.append("")
    problems = new.get("invariants", [])
    failed = [item for item in problems if not item.get("ok")]
    lines.append(f"Invariantes (no depois): {len(problems) - len(failed)} de {len(problems)} passaram.")
    for item in failed:
        lines.append(f"- FALHOU `{item['name']}`: {item.get('detail', '')}")
    lines.append("")
    if not changes:
        lines.append("**Nenhuma diferença** em nenhuma leitura.")
        return "\n".join(lines) + "\n"
    by_read: dict[str, list[tuple[int, Change]]] = {}
    for index, change in enumerate(changes):
        by_read.setdefault(change.read, []).append((index, change))
    lines.append(f"{len(changes)} diferença(s) em {len(by_read)} leitura(s); {len(allowed)} marcada(s) como explicada(s).")
    lines.append("")
    for read, items in by_read.items():
        lines += [f"## {read}", "", "| Situação | Caminho | Antes | Depois | Delta | % | |", "|---|---|---|---|---|---|---|"]
        for index, change in items:
            amount, percent = delta(change)
            mark = "explicada" if index in allowed else "**a explicar**"
            lines.append(
                f"| {change.kind} | `{change.path}` | {show(change.before)} | {show(change.after)} | {amount} | {percent} | {mark} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--allow", action="append", default=[], help="fnmatch pattern on '<read>:<path>' of an explained difference")
    parser.add_argument("--out", type=Path, help="write the Markdown report here too")
    args = parser.parse_args(argv)

    old, new = json.loads(args.before.read_text()), json.loads(args.after.read_text())
    changes = diff_snapshots(old, new)
    allowed = {i for i, c in enumerate(changes) if any(fnmatch.fnmatchcase(c.ref, pattern) for pattern in args.allow)}
    report = render(changes, allowed, old, new)
    print(report)
    if args.out:
        args.out.write_text(report)
    failed_invariants = any(not item.get("ok") for item in new.get("invariants", []))
    return 1 if (len(allowed) < len(changes) or failed_invariants) else 0


if __name__ == "__main__":
    sys.exit(main())
