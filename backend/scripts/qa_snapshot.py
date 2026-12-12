#!/usr/bin/env python3
"""Write a QA snapshot: the numbers the app shows, for a fixed world and a frozen "today".

    python scripts/qa_snapshot.py --out /tmp/depois.json                  # this checkout
    python scripts/qa_snapshot.py --into ../../securo-main --out /tmp/antes.json
    python scripts/qa_diff.py /tmp/antes.json /tmp/depois.json

`--into CHECKOUT_ROOT` runs the same reads on another checkout (typically a
worktree of origin/main): the support files in tests/qa_support are copied in
for the run and removed afterwards, so a checkout that predates this tool can
still be measured. Needs that checkout's backend dependencies (a `uv sync` in
its backend/, or pass --runner "uv run pytest").

Scenarios: demo (the public demo's fictional life), edge (a small world of
edge cases). The snapshot holds each read's status and body (ids replaced by
names), plus the invariants that held. See docs/adr/0116 and the qa-numeros skill.
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCENARIOS = ("demo", "edge")


def git_label(root: Path) -> str:
    try:
        sha = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        branch = subprocess.run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout.strip()
        return f"{branch or 'detached'}@{sha}{'+local changes' if dirty else ''}"
    except Exception:  # noqa: BLE001
        return "unknown"


def default_runner() -> str:
    try:
        import sqlalchemy  # noqa: F401
        import pytest  # noqa: F401
        return f"{shlex.quote(sys.executable)} -m pytest"
    except ImportError:
        return "uv run pytest"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path, help="snapshot file; with several scenarios, NAME-SCENARIO.json")
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="default: all")
    parser.add_argument("--into", type=Path, help="root of another checkout to measure instead of this one")
    parser.add_argument("--today", default="2026-04-28", help="the frozen date (default 2026-04-28)")
    parser.add_argument("--label", help="name for the snapshot (default: branch@sha)")
    parser.add_argument("--runner", default=default_runner(), help="how to start pytest (default: this Python if it has the backend's packages, else `uv run pytest`)")
    args = parser.parse_args(argv)

    root = (args.into or BACKEND.parent).resolve()
    backend = root / "backend"
    scenarios = args.scenario or list(SCENARIOS)
    target = backend / "tests" / "qa_support"
    copied = False
    if args.into and not target.exists():
        shutil.copytree(BACKEND / "tests" / "qa_support", target, ignore=shutil.ignore_patterns("__pycache__"))
        copied = True
    status = 0
    try:
        for scenario in scenarios:
            out = args.out if len(scenarios) == 1 else args.out.with_name(f"{args.out.stem}-{scenario}{args.out.suffix or '.json'}")
            out.parent.mkdir(parents=True, exist_ok=True)
            env = {
                **os.environ,
                "QA_SNAPSHOT_OUT": str(out.resolve()),
                "QA_SCENARIO": scenario,
                "QA_TODAY": args.today,
                "QA_LABEL": args.label or git_label(root),
            }
            command = [*shlex.split(args.runner), "tests/qa_support/runner.py", "-q", "-p", "no:cacheprovider", "--no-header"]
            result = subprocess.run(command, cwd=backend, env=env)
            if result.returncode != 0:
                status = result.returncode
                print(f"snapshot of {scenario} failed", file=sys.stderr)
            else:
                print(f"wrote {out}")
    finally:
        if copied:
            shutil.rmtree(target, ignore_errors=True)
    return status


if __name__ == "__main__":
    sys.exit(main())
