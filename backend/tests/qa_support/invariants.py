"""Rules every snapshot must obey, whatever the code does.

They run on the "after" snapshot only and are listed in the report: a broken
invariant means two screens (or a screen and the rows under it) disagree, which
no before/after comparison can say. Each check returns {"name", "ok", "detail"}.
Add a check when a bug showed that two numbers that must agree did not.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Callable

CENT = Decimal("0.01")


def num(value) -> Decimal:
    return Decimal(str(value or 0))


def _body(reads: dict, name: str):
    read = reads.get(name) or {}
    return read.get("body") if read.get("status") == 200 else None


def reads_succeed(reads: dict) -> tuple[bool, str]:
    failed = [f"{n} ({r['status']})" for n, r in reads.items() if r["status"] != 200]
    return not failed, ", ".join(failed)


def summary_net_is_income_minus_expense(reads: dict) -> tuple[bool, str]:
    summary = ((_body(reads, "transactions") or {}).get("summary")) or {}
    expected = num(summary.get("income")) - num(summary.get("expense"))
    return abs(expected - num(summary.get("net"))) <= CENT, f"income - expense = {expected}, net = {summary.get('net')}"


def listed_rows_match_total(reads: dict) -> tuple[bool, str]:
    body = _body(reads, "transactions") or {}
    if body.get("total", 0) > body.get("limit", 0):
        return True, "more rows than one page; not checked"
    return len(body.get("items", [])) == body.get("total"), f"{len(body.get('items', []))} rows, total {body.get('total')}"


def primary_amount_in_own_currency(reads: dict) -> tuple[bool, str]:
    body = _body(reads, "transactions") or {}
    primary = (body.get("summary") or {}).get("currency")
    bad = [
        f"{i.get('description')} {i.get('date')}"
        for i in body.get("items", [])
        if i.get("currency") == primary and i.get("amount_primary") is not None and abs(num(i["amount"]) - num(i["amount_primary"])) > CENT
    ]
    return not bad, "; ".join(bad[:5])


def transfers_cancel_out(reads: dict) -> tuple[bool, str]:
    items = (_body(reads, "transactions") or {}).get("items", [])
    total = Decimal(0)
    for item in items:
        if item.get("source") == "transfer" and item.get("amount_primary") is not None:
            total += num(item["amount_primary"]) * (1 if item.get("type") == "credit" else -1)
    return abs(total) <= CENT, f"transfers add up to {total}"


def cash_balance_is_sum_of_accounts(reads: dict) -> tuple[bool, str]:
    summary, accounts = _body(reads, "dashboard.summary"), _body(reads, "accounts")
    if summary is None or accounts is None:
        return True, "not available"
    per_currency: dict[str, Decimal] = defaultdict(Decimal)
    for account in accounts:
        if account.get("type") in ("checking", "savings") and not account.get("closed_at"):
            per_currency[account["currency"]] += num(account.get("current_balance"))
    problems = [
        f"{cur}: accounts {per_currency.get(cur, Decimal(0))}, dashboard {amount}"
        for cur, amount in (summary.get("cash_balance") or {}).items()
        if abs(per_currency.get(cur, Decimal(0)) - num(amount)) > CENT
    ]
    return not problems, "; ".join(problems)


def category_percentages_sum_to_100(reads: dict) -> tuple[bool, str]:
    rows = _body(reads, "dashboard.spending-by-category") or []
    if not rows:
        return True, "no spending"
    total = sum(num(r.get("percentage")) for r in rows)
    return abs(total - 100) <= Decimal("0.5"), f"percentages add up to {total}"


def free_to_spend_starts_from_cash(reads: dict) -> tuple[bool, str]:
    summary, free = _body(reads, "dashboard.summary"), _body(reads, "forecast.free-to-spend")
    if summary is None or free is None or len(summary.get("cash_balance") or {}) != 1:
        return True, "not checked (several currencies or unavailable)"
    expected = num(summary.get("cash_balance_primary"))
    return abs(expected - num(free.get("available_now"))) <= CENT, f"dashboard cash {expected}, free to spend starts at {free.get('available_now')}"


def debts_add_up(reads: dict) -> tuple[bool, str]:
    """The Debts screen's totals are its rows (ADR 0120), and an installment
    counted there is never more than what the installment overview has left."""
    body = _body(reads, "forecast.debts")
    if body is None:
        return True, "not checked (unavailable)"
    summary = body["summary"]
    debt = sum((num(i["balance"]) for i in body["with_interest"]), Decimal("0"))
    commitments = sum((num(i["balance"]) for i in body["without_interest"]), Decimal("0"))
    problems = []
    if abs(debt - num(summary["total_debt"])) > CENT:
        problems.append(f"with interest {debt} != total_debt {summary['total_debt']}")
    if abs(commitments - num(summary["total_commitments"])) > CENT:
        problems.append(f"without interest {commitments} != total_commitments {summary['total_commitments']}")
    if abs(num(summary["total_debt"]) + num(summary["total_commitments"]) - num(summary["grand_total"])) > CENT:
        problems.append("grand_total != total_debt + total_commitments")
    overview = _body(reads, "forecast.installments") or {}
    left = sum((num(p.get("remaining_amount")) for p in overview.get("purchases", [])), Decimal("0"))
    counted = sum((num(i["balance"]) for i in body["without_interest"] if i["kind"] == "installments"), Decimal("0"))
    if counted > left + CENT:
        problems.append(f"installments counted {counted} > left to pay {left}")
    return not problems, "; ".join(problems) or f"debt {debt}, commitments {commitments}"


CHECKS: list[tuple[str, Callable[[dict], tuple[bool, str]]]] = [
    ("every read answers 200", reads_succeed),
    ("transactions: net = income - expense", summary_net_is_income_minus_expense),
    ("transactions: rows listed = total", listed_rows_match_total),
    ("transactions: amount_primary = amount in the primary currency", primary_amount_in_own_currency),
    ("transfers cancel out in the primary currency", transfers_cancel_out),
    ("dashboard cash balance = sum of cash accounts' balances", cash_balance_is_sum_of_accounts),
    ("spending by category adds up to 100%", category_percentages_sum_to_100),
    ("free to spend starts from the dashboard's cash", free_to_spend_starts_from_cash),
    ("debts: totals are the rows, installments within what is left", debts_add_up),
]


def check(reads: dict) -> list[dict]:
    results = []
    for name, fn in CHECKS:
        try:
            ok, detail = fn(reads)
        except Exception as exc:  # noqa: BLE001 (a crashing check is a finding)
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        results.append({"name": name, "ok": bool(ok), "detail": detail})
    return results
