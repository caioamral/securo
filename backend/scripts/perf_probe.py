#!/usr/bin/env python3
"""Time the screens' reads over a bigger world, and compare two runs.

    python scripts/perf_probe.py --out /tmp/depois.json                       # this checkout
    python scripts/perf_probe.py --into ../../securo-main --out /tmp/antes.json
    python scripts/perf_probe.py --compare /tmp/antes.json /tmp/depois.json

The world is the demo's, with its history multiplied (--extra more
transactions over three years, default 20000), the view cache on over an
in-memory Redis as in production. Each read is timed cold (the first after a
change to the data, with its number of queries) and warm (the kept answer), and
the clicks inside a screen are timed too: every category opened in Budget vs.
actual, every card and bill in Card bills. Times come from an in-memory SQLite,
so read them as a comparison between two checkouts, not as the host's seconds.
`--into` works as in qa_snapshot.py: the support files are copied in for the run.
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
            shutil.copy(BACKEND / "tests" / "qa_support" / "perf_runner.py", target / "perf_runner.py")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PERF_OUT": str(args.out.resolve()),
        "PERF_EXTRA": str(args.extra),
        "PERF_RUNS": str(args.runs),
    }
    command = [*shlex.split(args.runner), "tests/qa_support/perf_runner.py", "-q", "-p", "no:cacheprovider", "--no-header"]
    try:
        status = subprocess.run(command, cwd=backend, env=env).returncode
    finally:
        if copied:
            shutil.rmtree(target, ignore_errors=True)
        elif args.into:
            (target / "perf_runner.py").unlink(missing_ok=True)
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

    print("| Leitura | Fria antes (ms) | Fria depois (ms) | Var. | Queries antes → depois |")
    print("|---|---:|---:|---:|---|")
    for name in sorted(new["reads"], key=lambda n: -new["reads"][n]["cold_ms"]):
        a, b = old["reads"].get(name), new["reads"][name]
        if a is None:
            continue
        print(f"| {name} | {a['cold_ms']} | {b['cold_ms']} | {pct(a['cold_ms'], b['cold_ms'])} | {a['queries']} → {b['queries']} |")
    if new.get("journey") and old.get("journey"):
        print("\n| Visita: telas em sequência após um salvar | Antes (ms) | Depois (ms) | Var. | Queries antes → depois |")
        print("|---|---:|---:|---:|---|")
        for name, b in new["journey"].items():
            a = old["journey"].get(name)
            if a is None:
                continue
            print(f"| {name} | {a['ms']} | {b['ms']} | {pct(a['ms'], b['ms'])} | {a['queries']} → {b['queries']} |")
        total_a = sum(v["ms"] for v in old["journey"].values())
        total_b = sum(v["ms"] for v in new["journey"].values())
        print(f"| **Total** | {total_a:.0f} | {total_b:.0f} | {pct(total_a, total_b)} | |")
    if new.get("assets_visit") and old.get("assets_visit"):
        print("\n| Patrimônio: abrir a tela e a Análise | Antes (ms) | Depois (ms) | Var. | Queries antes → depois |")
        print("|---|---:|---:|---:|---|")
        for name, b in new["assets_visit"].items():
            a = old["assets_visit"].get(name)
            if a:
                print(f"| {name} ({b['status']}) | {a['ms']} | {b['ms']} | {pct(a['ms'], b['ms'])} | {a['queries']} → {b['queries']} |")
    if new.get("dashboard_visit") and old.get("dashboard_visit"):
        print("\n| Painel logo depois de um salvar | Antes (ms) | Depois (ms) | Var. | Queries antes → depois |")
        print("|---|---:|---:|---:|---|")
        for name, b in new["dashboard_visit"].items():
            a = old["dashboard_visit"].get(name)
            if a:
                print(f"| {name} ({b['status']}) | {a['ms']} | {b['ms']} | {pct(a['ms'], b['ms'])} | {a['queries']} → {b['queries']} |")
        ta = sum(v["ms"] for v in old["dashboard_visit"].values())
        tb = sum(v["ms"] for v in new["dashboard_visit"].values())
        print(f"| **Total** | {ta:.0f} | {tb:.0f} | {pct(ta, tb)} | |")
    if new.get("budget_visit") and old.get("budget_visit"):
        print("\n| Orçamento logo depois de um salvar | Antes (ms) | Depois (ms) | Var. | Queries antes → depois |")
        print("|---|---:|---:|---:|---|")
        for name, b in new["budget_visit"].items():
            a = old["budget_visit"].get(name)
            if a:
                print(f"| {name} ({b['status']}) | {a['ms']} | {b['ms']} | {pct(a['ms'], b['ms'])} | {a['queries']} → {b['queries']} |")
        ta = sum(v["ms"] for v in old["budget_visit"].values())
        tb = sum(v["ms"] for v in new["budget_visit"].values())
        print(f"| **Total** | {ta:.0f} | {tb:.0f} | {pct(ta, tb)} | |")
    if new.get("saves") and old.get("saves"):
        print("\n| Salvar | Antes (ms) | Depois (ms) | Var. | Queries antes → depois |")
        print("|---|---:|---:|---:|---|")
        for name, b in new["saves"].items():
            a = old["saves"].get(name)
            if a:
                print(f"| {name} ({b['status']}) | {a['ms']} | {b['ms']} | {pct(a['ms'], b['ms'])} | {a['queries']} → {b['queries']} |")
    print("\n| Clique dentro da tela | 1º antes (ms) | 1º depois (ms) | Demais antes (ms) | Demais depois (ms) | Var. dos demais | Queries dos demais |")
    print("|---|---:|---:|---:|---:|---:|---|")
    for name, b in new["switch"].items():
        a = old["switch"].get(name)
        if a is None:
            continue
        print(
            f"| {name} ({b['opened']} aberturas) | {a['first_ms']} | {b['first_ms']} | {a['next_ms']} | {b['next_ms']} "
            f"| {pct(a['next_ms'], b['next_ms'])} | {a['next_queries']} → {b['next_queries']} |"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="where to write the timings")
    parser.add_argument("--into", type=Path, help="root of another checkout to measure instead of this one")
    parser.add_argument("--extra", type=int, default=20000, help="transactions added to the demo's history")
    parser.add_argument("--runs", type=int, default=3, help="repetitions of each read (the fastest counts)")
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
