#!/usr/bin/env python3
"""Count the rows and KB each read pulls from the database, and compare two runs.

    python scripts/egress_probe.py --out /tmp/depois.json                       # this checkout
    python scripts/egress_probe.py --into ../../securo-main --out /tmp/antes.json
    python scripts/egress_probe.py --compare /tmp/antes.json /tmp/depois.json

The Supabase free plan counts what the database sends back (ADR 0197). The world
is the demo grown to about the size of production (--transactions, default 7450);
each read runs cold (the data version bumped first, as after any commit) and the
rows and KB that came back from the database are set against the size of the
answer. Read the numbers as a comparison between two checkouts. `--into` works as
in perf_probe.py: the runner is copied in for the run.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))
from qa_snapshot import default_runner, git_label  # noqa: E402

RUNNER = "egress_runner.py"


def run(args) -> int:
    root = (args.into or BACKEND.parent).resolve()
    backend = root / "backend"
    target = backend / "tests" / "qa_support"
    copied = False
    if args.into:
        if not target.exists():
            shutil.copytree(BACKEND / "tests" / "qa_support", target, ignore=shutil.ignore_patterns("__pycache__"))
            copied = True
        else:
            shutil.copy(BACKEND / "tests" / "qa_support" / RUNNER, target / RUNNER)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "EGRESS_OUT": str(args.out.resolve()), "EGRESS_TX": str(args.transactions)}
    command = [*shlex.split(args.runner), f"tests/qa_support/{RUNNER}", "-q", "--no-header"]
    try:
        status = subprocess.run(command, cwd=backend, env=env).returncode
    finally:
        if copied:
            shutil.rmtree(target, ignore_errors=True)
        elif args.into:
            (target / RUNNER).unlink(missing_ok=True)
    if status == 0:
        data = json.loads(args.out.read_text())
        data["label"] = args.label or git_label(root)
        args.out.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        print(f"wrote {args.out}")
    return status


def compare(before: Path, after: Path) -> None:
    old, new = json.loads(before.read_text()), json.loads(after.read_text())
    print(f"Antes: {old.get('label', '?')} · Depois: {new.get('label', '?')} · {new['transactions']} transações\n")

    def pct(a: float, b: float) -> str:
        return f"{(b - a) / a * 100:+.0f}%" if a else "-"

    print("| Leitura (a frio) | KB antes | KB depois | Var. | Linhas antes → depois | Queries antes → depois | Resposta (KB) |")
    print("|---|---:|---:|---:|---|---|---:|")
    total_a = total_b = 0.0
    for name in sorted(new["reads"], key=lambda n: -new["reads"][n]["kb"]):
        a, b = old["reads"].get(name), new["reads"][name]
        if a is None:
            continue
        total_a += a["kb"]
        total_b += b["kb"]
        print(
            f"| {name} | {a['kb']} | {b['kb']} | {pct(a['kb'], b['kb'])} | {a['rows']} → {b['rows']} "
            f"| {a['queries']} → {b['queries']} | {b['response_kb']} |"
        )
    print(f"| **Total** | {total_a:.0f} | {total_b:.0f} | {pct(total_a, total_b)} | | | |")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="where to write the counts")
    parser.add_argument("--into", type=Path, help="root of another checkout to measure instead of this one")
    parser.add_argument("--transactions", type=int, default=7450, help="size of the world")
    parser.add_argument("--label", help="name for the run (default: branch@sha)")
    parser.add_argument("--runner", default=default_runner())
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    if args.compare:
        compare(*args.compare)
        return 0
    if not args.out:
        parser.error("--out is required")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
