"""Times the screens' reads over a bigger world. Run through scripts/perf_probe.py, not by hand.

A pytest module (not collected by the suite: the name is not test_*) so it
reuses tests/conftest.py like runner.py: the demo world, the real app through
the ASGI client, an in-memory SQLite. The demo's history is multiplied
(``PERF_EXTRA`` more transactions over three years) so a read takes long enough
to measure, the view cache is on over an in-memory Redis, as in production, and
every read is timed:

* ``cold``: the first read after a change to the data (what a person waits for
  after saving), with the queries it ran;
* ``warm``: the same read again (the kept answer);
* ``journey``: several screens opened one after the other after one change;
* ``switch``: the reads a person makes by clicking inside a screen, each one
  new to the view cache: every category opened in Budget vs. actual, every
  card and several of its bills in Card bills. ``first`` is the one after a
  change to the data, ``next`` the average of the others.
"""
from __future__ import annotations

import json
import re
import os
import random
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import event, select

from app.core import view_cache
from app.core.config import get_settings
from app.models.transaction import Transaction
from app.services.credit_card_service import apply_effective_date
from tests.conftest import engine
from tests.qa_support import scenarios
from tests.qa_support.runner import MONTH, READS


class _Redis:
    """The Redis commands the view cache uses, in memory."""

    def __init__(self, store: dict):
        self.store = store

    async def get(self, key):
        return self.store.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = value.encode() if isinstance(value, str) else value
        return True

    async def hset(self, name, field, value):
        self.store.setdefault(name, {})[field.encode()] = str(value).encode()

    async def hgetall(self, name):
        return dict(self.store.get(name, {}))

    async def hdel(self, name, field):
        self.store.get(name, {}).pop(field if isinstance(field, bytes) else field.encode(), None)


class _AsyncRedis(_Redis):
    async def set(self, key, value, nx=False, ex=None):
        return _Redis.set(self, key, value, nx=nx, ex=ex)


async def _grow(session, workspace_id, extra: int) -> int:
    """More history: copies of the world's own spending, shifted back in time."""
    rows = (
        await session.scalars(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.type == "debit",
                Transaction.category_id.is_not(None),
                Transaction.source != "opening_balance",
            )
        )
    ).all()
    if not rows or extra <= 0:
        return 0
    accounts = {a.id: a for a in await _accounts(session, workspace_id)}
    rng = random.Random(7)
    added = 0
    while added < extra:
        batch = []
        for _ in range(min(2000, extra - added)):
            base = rng.choice(rows)
            when = base.date - timedelta(days=rng.randint(30, 1100))
            copy = Transaction(
                id=uuid.uuid4(), user_id=base.user_id, workspace_id=base.workspace_id, account_id=base.account_id,
                category_id=base.category_id, category_source="manual", description=base.description,
                amount=base.amount, currency=base.currency, date=when, type="debit", source="manual",
                status="posted", amount_primary=base.amount_primary, fx_rate_used=base.fx_rate_used,
                is_read=True,
            )
            apply_effective_date(copy, accounts[base.account_id])
            batch.append(copy)
        session.add_all(batch)
        await session.commit()
        added += len(batch)
    return added


async def _grow_assets(session, user_id, workspace_id, count: int) -> int:
    """A portfolio with history: holdings with a value a month for three years."""
    from decimal import Decimal

    from app.models.asset import Asset
    from app.models.asset_value import AssetValue

    rng = random.Random(11)
    for position in range(count):
        asset = Asset(
            id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id, name=f"Carteira {position}",
            type="investment", currency="BRL", valuation_method="manual",
            purchase_price=Decimal("5000.00"), purchase_date=date(2023, 6, 1), position=100 + position,
        )
        session.add(asset)
        await session.flush()
        month = date(2023, 6, 1)
        amount = Decimal("5000.00")
        values = []
        while month <= date(2026, 4, 1):
            amount = (amount * Decimal(str(1 + rng.uniform(-0.01, 0.025)))).quantize(Decimal("0.01"))
            values.append(AssetValue(asset_id=asset.id, workspace_id=workspace_id, amount=amount, date=month, source="manual"))
            month = date(month.year + (month.month // 12), month.month % 12 + 1, 1)
        session.add_all(values)
    await session.commit()
    return count


async def _accounts(session, workspace_id):
    from app.models.account import Account

    return (await session.scalars(select(Account).where(Account.workspace_id == workspace_id))).all()


@pytest_asyncio.fixture
async def cache_on(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(get_settings(), "view_cache_enabled", True)
    monkeypatch.setattr(view_cache, "_async_redis", _AsyncRedis(store))
    monkeypatch.setattr(view_cache, "_sync_redis", _Redis(store))
    monkeypatch.setattr(view_cache, "_installed", False)
    view_cache.install()
    yield store


@pytest.mark.skipif(not os.environ.get("PERF_OUT"), reason="run through scripts/perf_probe.py")
async def test_time_the_reads(cache_on, session, client, test_user, test_workspace, auth_headers, monkeypatch):
    from tests.qa_support.runner import _Frozen

    today = date(2026, 4, 28)
    _Frozen.frozen = today
    monkeypatch.setattr("app.core.app_clock.datetime", _Frozen)
    await scenarios.BUILDERS["demo"](session, test_user, test_workspace)
    grown = await _grow(session, test_workspace.id, int(os.environ.get("PERF_EXTRA", "20000")))
    await _grow_assets(session, test_user.id, test_workspace.id, int(os.environ.get("PERF_ASSETS", "40")))
    total = len(list(await session.scalars(select(Transaction.id).where(Transaction.workspace_id == test_workspace.id))))

    queries: dict[str, Any] = {"n": 0}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _count(conn, cursor, statement, *_args):
        queries["n"] += 1
        if os.environ.get("PERF_SQL"):
            queries.setdefault("log", []).append(statement)

    def change_data():
        """What a save does to the cache."""
        view_cache.bump_version()
        clear = getattr(view_cache, "clear_shared", None)
        if clear:
            clear()

    async def read(path, query):
        queries["n"] = 0
        queries["log"] = []
        start = time.perf_counter()
        response = await client.get(path, params=query, headers=auth_headers)
        return response, (time.perf_counter() - start) * 1000, queries["n"]

    runs = int(os.environ.get("PERF_RUNS", "3"))
    result: dict = {"transactions": total, "added": grown, "reads": {}, "switch": {}}

    categories = (await client.get("/api/categories", headers=auth_headers)).json()
    by_name = {c["name"]: c["id"] for c in categories}

    for name, path, query in READS:
        if "{category:" in path:
            continue
        colds, warms, counts = [], [], []
        for _ in range(runs):
            change_data()
            response, cold, count = await read(path, query)
            if response.status_code != 200:
                break
            _, warm, _ = await read(path, query)
            colds.append(cold)
            warms.append(warm)
            counts.append(count)
        if colds:
            result["reads"][name] = {
                "cold_ms": round(min(colds), 1), "warm_ms": round(min(warms), 1), "queries": counts[0],
            }

    # Opening each category of the budget report, one after the other.
    report = (await client.get("/api/forecast/budget-report", params={"month": MONTH}, headers=auth_headers)).json()
    lines = [line for line in report["months"][-1]["lines"] if line["category_id"]]
    opened = [line["category_id"] for line in lines][:8]
    del by_name
    timings = []
    change_data()
    for category_id in opened:
        response, ms, count = await read(f"/api/forecast/budget-report/categories/{category_id}", {"month": MONTH})
        if response.status_code == 200:
            timings.append((ms, count))
    if timings:
        rest = timings[1:] or timings
        result["switch"]["budget-report: open a category"] = {
            "opened": len(timings),
            "first_ms": round(timings[0][0], 1), "first_queries": timings[0][1],
            "next_ms": round(sum(t[0] for t in rest) / len(rest), 1),
            "next_queries": round(sum(t[1] for t in rest) / len(rest), 1),
        }

    # Opening each card and several of its bills in Card bills.
    change_data()
    first = (await client.get("/api/forecast/card-bills", headers=auth_headers)).json()
    timings = []
    change_data()
    for card in first.get("cards", []):
        for bill in card["bills"][:4]:
            response, ms, count = await read(
                "/api/forecast/card-bills", {"account_id": card["account_id"], "due_date": bill["due_date"]}
            )
            if response.status_code == 200:
                timings.append((ms, count))
    if timings:
        rest = timings[1:] or timings
        result["switch"]["card-bills: another card or bill"] = {
            "opened": len(timings),
            "first_ms": round(timings[0][0], 1), "first_queries": timings[0][1],
            "next_ms": round(sum(t[0] for t in rest) / len(rest), 1),
            "next_queries": round(sum(t[1] for t in rest) / len(rest), 1),
        }

    # A visit that opens several screens that read the same data, one after
    # the other, after a single change to it: what each one costs on its turn.
    result["journey"] = {}
    change_data()
    for name, path, query in (
        ("forecast.debts", "/api/forecast/debts", {}),
        ("forecast.income-consumption", "/api/forecast/income-consumption", {"month": MONTH}),
        ("reports.money-map", "/api/reports/money-map", {}),
        ("reports.money-map.types", "/api/reports/money-map", {"group_by": "spending_type"}),
        ("reports.money-map.natures", "/api/reports/money-map", {"group_by": "nature"}),
        ("reports.money-map.forecast", "/api/reports/money-map", {"forecast": "true"}),
        ("reports.money-map.people", "/api/reports/money-map", {"forecast": "true", "scope": "all"}),
        ("budgets.close.current", "/api/budgets/close/2026-04-01", {}),
        ("forecast.cash-plan", "/api/forecast/cash-plan", {"months": 6}),
        ("forecast.free-to-spend", "/api/forecast/free-to-spend", {}),
        ("forecast.card-bills", "/api/forecast/card-bills", {}),
    ):
        response, ms, count = await read(path, query)
        if response.status_code == 200:
            result["journey"][name] = {"ms": round(ms, 1), "queries": count}

    # Saving: the write itself, and the first screen that is read after it.
    result["saves"] = {}
    listing = (await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)).json()
    items = listing["items"] if isinstance(listing, dict) else listing
    target = next(t for t in items if t.get("category_id") and not t.get("transfer_pair_id") and not t.get("total_installments"))
    other = next(c["id"] for c in categories if c["id"] != target["category_id"] and not c.get("is_system"))
    for name, path, body in (
        ("transação: trocar a categoria", f"/api/transactions/{target['id']}", {"category_id": other}),
        ("transação: trocar a categoria de volta", f"/api/transactions/{target['id']}", {"category_id": target["category_id"]}),
    ):
        change_data()
        queries["n"] = 0
        queries["log"] = []
        start = time.perf_counter()
        response = await client.patch(path, json=body, headers=auth_headers)
        result["saves"][name] = {
            "ms": round((time.perf_counter() - start) * 1000, 1), "queries": queries["n"], "status": response.status_code,
        }
        if os.environ.get("PERF_SQL"):
            from collections import Counter
            top = Counter(re.sub(r"\s+", " ", q)[:110] for q in queries["log"]).most_common(12)
            print("SAVE", name, queries["n"], top)

    # The main page, opened right after a save: every card asks at once.
    change_data()
    result["dashboard_visit"] = {}
    for name, path, query in (
        ("dashboard.summary", "/api/dashboard/summary", {"month": MONTH}),
        ("dashboard.spending", "/api/dashboard/spending-by-category", {"month": MONTH}),
        ("dashboard.monthly-trend", "/api/dashboard/monthly-trend", {"months": 6}),
        ("dashboard.balance-history", "/api/dashboard/balance-history", {"month": MONTH}),
        ("dashboard.projected", "/api/dashboard/projected-transactions", {"month": MONTH}),
        ("dashboard.upcoming", "/api/dashboard/upcoming", {}),
        ("dashboard.month-compare", "/api/dashboard/month-compare", {}),
        ("dashboard.category-average", "/api/dashboard/category-average", {}),
        ("budgets.comparison", "/api/budgets/comparison", {"month": MONTH}),
        ("reports.net-worth", "/api/reports/net-worth", {"months": 6, "interval": "monthly"}),
        ("forecast.free-to-spend", "/api/forecast/free-to-spend", {}),
        ("forecast.cash-plan", "/api/forecast/cash-plan", {"months": 6}),
        ("forecast.card-recurring", "/api/forecast/card-recurring", {}),
        ("forecast.installments", "/api/forecast/installments", {}),
        ("accounts", "/api/accounts", {}),
    ):
        response, ms, count = await read(path, query)
        if os.environ.get("PERF_SQL"):
            from collections import Counter
            top = Counter(re.sub(r"\s+", " ", q)[:120] for q in queries["log"][-count:]).most_common(8)
            print("DSQL", name, count, top)
        result["dashboard_visit"][name] = {"ms": round(ms, 1), "queries": count, "status": response.status_code}

    # The budget page, opened after a save: its list, the series, the suggestions and the
    # six months it compares against, each one a request of its own.
    change_data()
    result["budget_visit"] = {}
    prior = ["2025-10-01", "2025-11-01", "2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01"]
    for name, path, query in (
        ("budgets", "/api/budgets", {"month": MONTH}),
        ("budgets.series", "/api/budgets", {}),
        ("forecast.budget-report.mix", "/api/forecast/budget-report", {"months": 1}),
        ("budgets.suggestions", "/api/budgets/suggestions", {"month": MONTH}),
        ("budgets.close-pending", "/api/budgets/close/pending", {}),
        *(("budgets.comparison " + day[:7], "/api/budgets/comparison", {"month": day}) for day in prior),
    ):
        response, ms, count = await read(path, query)
        if os.environ.get("PERF_SQL") and name.startswith("budgets.comparison 2025-10"):
            from collections import Counter
            top = Counter(re.sub(r"\s+", " ", q)[:150] for q in queries["log"][-count:]).most_common(14)
            print("BSQL", count, top)
        result["budget_visit"][name] = {"ms": round(ms, 1), "queries": count, "status": response.status_code}

    # Opening Assets and then its Analysis tab, after one change.
    change_data()
    result["assets_visit"] = {}
    for name, path, query in (
        ("assets", "/api/assets", {}),
        ("assets.portfolio-trend", "/api/assets/portfolio-trend", {}),
        ("assets.portfolio-invested", "/api/assets/portfolio-invested", {}),
        ("assets.performance", "/api/assets/performance", {}),
        ("assets.allocation", "/api/assets/analysis/allocation", {}),
        ("assets.illiquid-returns", "/api/assets/analysis/illiquid-returns", {}),
        ("assets.commitments", "/api/assets/analysis/commitments", {"months": 36}),
        ("assets.targets", "/api/assets/analysis/targets", {}),
        ("assets.incomes", "/api/assets/incomes", {"start_date": "2025-01-01", "end_date": "2026-12-31"}),
    ):
        response, ms, count = await read(path, query)
        if os.environ.get("PERF_SQL"):
            from collections import Counter
            top = Counter(re.sub(r"\s+", " ", q)[:140] for q in queries.get("log", [])[-count:]).most_common(4)
            print("SQL", name, count, top)
        result["assets_visit"][name] = {"ms": round(ms, 1), "queries": count, "status": response.status_code}

    Path(os.environ["PERF_OUT"]).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
