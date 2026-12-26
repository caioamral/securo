"""Writes one QA snapshot. Run through scripts/qa_snapshot.py, not by hand.

It is a pytest module (not collected by the suite: the name is not test_*) so
it reuses tests/conftest.py: in-memory SQLite, the same shims, the same
fixtures, the real app through the ASGI client. The clock is frozen, the
scenario written, a fixed list of reads called, and the answers saved as JSON
with every id replaced by a stable name, so two runs of the same code are
byte-identical and two runs of different code differ only where the numbers do.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path

import pytest

from tests.qa_support import invariants, scenarios

MONTH = "2026-04-01"
DROP_KEYS = {"created_at", "updated_at", "last_synced_at", "last_login_at"}
UUID_RE = re.compile(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}")

#: (name, path, query). One entry per number a person can see on a screen.
READS: list[tuple[str, str, dict]] = [
    ("accounts", "/api/accounts", {}),
    ("categories", "/api/categories", {}),
    ("transactions", "/api/transactions", {"limit": 500}),
    ("budgets", "/api/budgets", {"month": MONTH}),
    ("budgets.rollover", "/api/budgets/rollover-summary", {"month": MONTH}),
    ("budgets.comparison", "/api/budgets/comparison", {"month": MONTH}),
    ("budgets.suggestions", "/api/budgets/suggestions", {"month": MONTH}),
    # A tighter suggestion (ADR 0123): the cut from the cuttable, then the reducible categories.
    ("budgets.suggestions.cut", "/api/budgets/suggestions", {"month": MONTH, "cut": "300"}),
    ("goals", "/api/goals", {}),
    ("assets", "/api/assets", {}),
    # The portfolio's Analysis tab (ADR 0133). Its month-by-month return reads the CDI from
    # outside, so it stays out of the frozen world.
    # The same engine with nothing to compare reads no index, so its return is here instead.
    ("assets.performance", "/api/assets/performance", {"period": "1y"}),
    ("assets.allocation", "/api/assets/analysis/allocation", {}),
    ("assets.commitments", "/api/assets/analysis/commitments", {"months": 36}),
    ("assets.targets", "/api/assets/analysis/targets", {}),
    # What the holdings paid out, read from the accounts (ADR 0139).
    ("assets.incomes", "/api/assets/incomes", {"start_date": "2025-01-01", "end_date": "2026-12-31"}),
    ("recurring", "/api/recurring-transactions", {}),
    ("recurring.summary", "/api/recurring-transactions/summary", {"month": MONTH}),
    ("dashboard.summary", "/api/dashboard/summary", {"month": MONTH}),
    ("dashboard.spending-by-category", "/api/dashboard/spending-by-category", {"month": MONTH}),
    ("dashboard.monthly-trend", "/api/dashboard/monthly-trend", {"months": 6}),
    ("dashboard.balance-history", "/api/dashboard/balance-history", {"month": MONTH}),
    ("dashboard.projected", "/api/dashboard/projected-transactions", {"month": MONTH}),
    ("reports.net-worth", "/api/reports/net-worth", {"months": 6, "interval": "monthly"}),
    ("reports.income-expenses", "/api/reports/income-expenses", {"months": 6, "interval": "monthly"}),
    ("reports.cash-flow", "/api/reports/cash-flow", {"months": 6, "interval": "monthly"}),
    ("reports.category-statement", "/api/reports/category-statement", {"month": MONTH[:7], "months": 3}),
    ("reports.money-map", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28"}),
    ("reports.money-map.types", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28", "group_by": "spending_type"}),
    ("reports.money-map.natures", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28", "group_by": "nature"}),
    ("reports.money-map.forecast", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28", "forecast": "true"}),
    ("reports.money-map.people", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28", "scope": "all"}),
    ("reports.money-map.people-forecast", "/api/reports/money-map", {"start_date": MONTH, "end_date": "2026-04-28", "forecast": "true", "scope": "all"}),
    ("forecast.cash-plan", "/api/forecast/cash-plan", {"months": 6}),
    ("forecast.free-to-spend", "/api/forecast/free-to-spend", {}),
    ("forecast.budget-report", "/api/forecast/budget-report", {"month": MONTH}),
    ("forecast.income-consumption", "/api/forecast/income-consumption", {"month": MONTH}),
    ("forecast.card-bills", "/api/forecast/card-bills", {}),
    ("forecast.installments", "/api/forecast/installments", {}),
    ("forecast.debts", "/api/forecast/debts", {}),
    ("forecast.card-recurring", "/api/forecast/card-recurring", {}),
    ("forecast.card-recurring.mine", "/api/forecast/card-recurring", {"scope": "mine"}),
    ("forecast.card-recurring.others", "/api/forecast/card-recurring", {"scope": "others"}),
    ("forecast.card-bills.others", "/api/forecast/card-bills", {"scope": "others"}),
    ("forecast.cashflow", "/api/forecast/cashflow", {"horizon_days": 90}),
    ("forecast.recurring", "/api/forecast/recurring", {}),
    ("budgets.close", "/api/budgets/close/2026-03-01", {}),
    # The month being lived: its budget rows, one per side for a category with money in and out apart.
    ("budgets.close.current", "/api/budgets/close/2026-04-01", {}),
    # One category opened; "{category:Name}" is the id of the category with that name.
    ("forecast.budget-category.Assinaturas", "/api/forecast/budget-report/categories/{category:Assinaturas}",
     {"month": MONTH}),
    ("forecast.budget-category.Compras", "/api/forecast/budget-report/categories/{category:Compras}",
     {"month": MONTH}),
    # A group's balances; "{group:Name}" is the id of the group with that name (ADR 0200).
    ("groups", "/api/groups", {}),
    ("groups.balances.Viagem", "/api/groups/{group:Viagem}/balances", {}),
]
CATEGORY_RE = re.compile(r"\{category:([^}]+)\}")
GROUP_RE = re.compile(r"\{group:([^}]+)\}")


class _Frozen(datetime):
    """datetime whose now() is noon of the frozen day, in the zone asked for."""

    frozen: date = date(2026, 4, 28)

    @classmethod
    def now(cls, tz=None):
        return datetime(cls.frozen.year, cls.frozen.month, cls.frozen.day, 12, 0, tzinfo=tz)


def _labels(bodies: dict) -> dict[str, str]:
    """id -> stable name, from the lists that name things."""
    labels: dict[str, str] = {}
    for read, prefix in (("accounts", "account"), ("categories", "category"), ("goals", "goal"), ("assets", "asset"), ("groups", "group")):
        body = bodies.get(read)
        if isinstance(body, list):
            for item in body:
                if isinstance(item, dict) and item.get("id") and item.get("name"):
                    labels[str(item["id"]).replace("-", "")] = f"{prefix}:{item['name']}"
    return labels


def normalize(bodies: dict) -> dict:
    labels = _labels(bodies)
    unknown: dict[str, str] = {}

    def swap(match: re.Match) -> str:
        key = match.group(0).replace("-", "")
        return labels.get(key) or unknown.setdefault(key, "<id>")

    def walk(value):
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items() if k not in DROP_KEYS}
        if isinstance(value, list):
            items = [walk(v) for v in value]
            # Ties come back in database order, which follows random ids; sort
            # lists of objects so two runs of the same code write the same file.
            if items and all(isinstance(i, dict) for i in items):
                items.sort(key=lambda x: json.dumps(x, sort_keys=True, default=str))
            return items
        if isinstance(value, str):
            return UUID_RE.sub(swap, value)
        return value

    return walk(bodies)


@pytest.mark.skipif(not os.environ.get("QA_SNAPSHOT_OUT"), reason="run through scripts/qa_snapshot.py")
async def test_write_snapshot(session, client, test_user, test_workspace, auth_headers, monkeypatch):
    scenario = os.environ.get("QA_SCENARIO", "demo")
    today = date.fromisoformat(os.environ.get("QA_TODAY", "2026-04-28"))
    _Frozen.frozen = today
    monkeypatch.setattr("app.core.app_clock.datetime", _Frozen)

    await scenarios.BUILDERS[scenario](session, test_user, test_workspace)

    raw: dict[str, dict] = {}
    for name, path, query in READS:
        if wanted := CATEGORY_RE.search(path):
            ids = [c["id"] for c in raw.get("categories", {}).get("body") or [] if c.get("name") == wanted.group(1)]
            if not ids:
                continue
            path = CATEGORY_RE.sub(ids[0], path)
        if wanted := GROUP_RE.search(path):
            ids = [g["id"] for g in raw.get("groups", {}).get("body") or [] if g.get("name") == wanted.group(1)]
            if not ids:
                continue
            path = GROUP_RE.sub(ids[0], path)
        response = await client.get(path, params=query, headers=auth_headers)
        try:
            body = response.json()
        except ValueError:
            body = response.text
        raw[name] = {"status": response.status_code, "body": body}

    labels_input = {name: item["body"] for name, item in raw.items()}
    normalized = normalize(labels_input)
    reads = {name: {"status": raw[name]["status"], "body": normalized[name]} for name in raw}
    snapshot = {
        "meta": {
            "scenario": scenario,
            "today": today.isoformat(),
            "label": os.environ.get("QA_LABEL", "?"),
        },
        "reads": reads,
        "invariants": invariants.check(reads),
    }
    Path(os.environ["QA_SNAPSHOT_OUT"]).write_text(json.dumps(snapshot, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
