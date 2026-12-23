"""Rows and KB each read pulls from the database over a world grown to production size (ADR 0197).

Run through ``scripts/egress_probe.py``. It counts on its own, by wrapping how
SQLAlchemy reads a result, so it also runs in a checkout that does not have
``request_timing.measure`` (the main branch, for ``--compare``).
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import cursor as sa_cursor

from app.core import view_cache
from app.models.transaction import Transaction
from tests.conftest import engine
from tests.qa_support import scenarios
from tests.qa_support.perf_runner import _grow, cache_on  # noqa: F401
from tests.qa_support.runner import MONTH

STATE: dict = {"rows": 0, "bytes": 0, "stmt": None, "by": Counter(), "bytes_by": Counter()}


def _size(row) -> int:
    n = 0
    for v in row:
        if v is None:
            continue
        n += len(v) if isinstance(v, (bytes, str)) else len(str(v))
    return n + 4 * len(row)


def _account(rows):
    tbl = "?"
    if STATE["stmt"]:
        m = re.search(r"\bFROM\s+(\w+)", STATE["stmt"])
        tbl = m.group(1) if m else "?"
    for r in rows:
        b = _size(r)
        STATE["rows"] += 1
        STATE["bytes"] += b
        STATE["by"][tbl] += 1
        STATE["bytes_by"][tbl] += b


def _wrap(cls):
    orig_all, orig_many, orig_one = cls.fetchall, cls.fetchmany, cls.fetchone

    def fetchall(self, result, dbapi_cursor):
        rows = orig_all(self, result, dbapi_cursor)
        _account(rows)
        return rows

    def fetchmany(self, result, dbapi_cursor, size=None):
        rows = orig_many(self, result, dbapi_cursor, size)
        _account(rows)
        return rows

    def fetchone(self, result, dbapi_cursor, hard_close=False):
        row = orig_one(self, result, dbapi_cursor, hard_close)
        if row is not None:
            _account([row])
        return row

    cls.fetchall, cls.fetchmany, cls.fetchone = fetchall, fetchmany, fetchone


_wrap(sa_cursor.CursorFetchStrategy)


@pytest.mark.skipif(not os.environ.get("EGRESS_OUT"), reason="run through scripts/egress_probe.py")
async def test_egress(cache_on, session, client, test_user, test_workspace, auth_headers, monkeypatch):  # noqa: F811
    from tests.qa_support.runner import _Frozen

    _Frozen.frozen = date(2026, 4, 28)
    monkeypatch.setattr("app.core.app_clock.datetime", _Frozen)
    await scenarios.BUILDERS["demo"](session, test_user, test_workspace)
    base = len(list(await session.scalars(select(Transaction.id).where(Transaction.workspace_id == test_workspace.id))))
    target = int(os.environ.get("EGRESS_TX", "7450"))  # about the size of production
    await _grow(session, test_workspace.id, max(target - base, 0))
    total = len(list(await session.scalars(select(Transaction.id).where(Transaction.workspace_id == test_workspace.id))))

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _stmt(conn, cursor, statement, *_a):
        STATE["stmt"] = statement
        STATE["q"] = STATE.get("q", 0) + 1

    reads = [
        ("dashboard.summary", "/api/dashboard/summary", {"month": MONTH}),
        ("dashboard.spending", "/api/dashboard/spending-by-category", {"month": MONTH}),
        ("dashboard.monthly-trend", "/api/dashboard/monthly-trend", {"months": 6}),
        ("dashboard.balance-history", "/api/dashboard/balance-history", {"month": MONTH, "netting": "true"}),
        ("dashboard.balance-history-months", "/api/dashboard/balance-history/months", {}),
        ("dashboard.projected", "/api/dashboard/projected-transactions", {"month": MONTH}),
        ("budgets.comparison", "/api/budgets/comparison", {"month": MONTH}),
        ("reports.net-worth", "/api/reports/net-worth", {"months": 6, "interval": "monthly"}),
        ("reports.money-map", "/api/reports/money-map", {}),
        ("forecast.free-to-spend", "/api/forecast/free-to-spend", {}),
        ("forecast.cash-plan", "/api/forecast/cash-plan", {"months": 6}),
        ("forecast.card-recurring", "/api/forecast/card-recurring", {}),
        ("forecast.installments", "/api/forecast/installments", {}),
        ("accounts", "/api/accounts", {}),
        ("transactions.page", "/api/transactions", {"limit": 50}),
        ("forecast.income-consumption", "/api/forecast/income-consumption", {"month": MONTH}),
        ("forecast.debts", "/api/forecast/debts", {}),
        ("forecast.card-bills", "/api/forecast/card-bills", {}),
        ("forecast.budget-report", "/api/forecast/budget-report", {"month": MONTH}),
        ("health", "/api/health", {}),
    ]
    out = {"transactions": total, "reads": {}}
    for name, path, query in reads:
        view_cache.bump_version()
        clear = getattr(view_cache, "clear_shared", None)
        if clear:
            clear()
        for k in ("rows", "bytes", "q"):
            STATE[k] = 0
        STATE["by"], STATE["bytes_by"] = Counter(), Counter()
        r = await client.get(path, params=query, headers=auth_headers)
        out["reads"][name] = {
            "status": r.status_code, "queries": STATE["q"], "rows": STATE["rows"], "kb": round(STATE["bytes"] / 1024, 1),
            "top": {t: [STATE["by"][t], round(STATE["bytes_by"][t] / 1024, 1)] for t, _ in STATE["bytes_by"].most_common(4)},
            "response_kb": round(len(r.content) / 1024, 1),
        }
    Path(os.environ["EGRESS_OUT"]).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
