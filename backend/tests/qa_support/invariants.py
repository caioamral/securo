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
    """The Debts screen's totals are its rows (ADR 0126, ADR 0140), and an installment
    counted there is never more than what the installment overview has left."""
    body = _body(reads, "forecast.debts")
    if body is None:
        return True, "not checked (unavailable)"
    summary = body["summary"]
    # The contracts being paid off are debt too (ADR 0140).
    contracts = sum((num(i["balance"]) for i in body.get("contracts", [])), Decimal("0"))
    debt = sum((num(i["balance"]) for i in body["with_interest"]), Decimal("0")) + contracts
    commitments = sum((num(i["balance"]) for i in body["without_interest"]), Decimal("0"))
    problems = []
    if abs(debt - num(summary["total_debt"])) > CENT:
        problems.append(f"with interest and contracts {debt} != total_debt {summary['total_debt']}")
    if abs(contracts - num(summary.get("total_contracts", 0))) > CENT:
        problems.append(f"contracts {contracts} != total_contracts {summary.get('total_contracts')}")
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


def exposure_adds_the_contracts_debts_lists(reads: dict) -> tuple[bool, str]:
    """The allocation's exposure view is all wealth plus what the contracts still
    owe, and that is the balance the Debts page lists for them (ADR 0141)."""
    allocation = _body(reads, "assets.allocation")
    debts = _body(reads, "forecast.debts")
    if allocation is None or allocation.get("exposure") is None:
        return True, "not checked (unavailable)"
    owed = num(allocation.get("contracts_owed", 0))
    problems = []
    if abs(num(allocation["exposure"]["total"]) - num(allocation["wealth"]["total"]) - owed) > CENT:
        problems.append(f"exposure {allocation['exposure']['total']} != wealth {allocation['wealth']['total']} + {owed}")
    if debts is not None:
        listed = sum(
            (num(i["balance"]) for i in debts.get("contracts", []) if not i.get("balance_unknown")), Decimal("0")
        )
        if abs(listed - owed) > CENT:
            problems.append(f"contracts owed {owed} != Debts contracts {listed}")
    return not problems, "; ".join(problems) or f"contracts owed {owed}"


def spending_types_add_up_to_consumption(reads: dict) -> tuple[bool, str]:
    body = _body(reads, "forecast.income-consumption")
    months = [m for m in (body or {}).get("months", []) if m.get("by_spending_type")]
    if not months:
        return True, "not on this version"
    off = [
        m["month"] for m in months
        if abs(sum(num(v) for v in m["by_spending_type"].values()) - num(m.get("consumption"))) > CENT
    ]
    return not off, f"{len(months)} months add up" if not off else f"months off: {off}"


def budget_types_add_up_to_the_month(reads: dict) -> tuple[bool, str]:
    body = _body(reads, "forecast.budget-report")
    months = [m for m in (body or {}).get("months", []) if "by_spending_type" in m]
    if not months:
        return True, "not on this version"
    off = []
    for m in months:
        for field, total in (("planned", "planned_outflow"), ("actual", "actual_outflow"), ("unbudgeted", "unbudgeted_outflow")):
            if abs(sum(num(s[field]) for s in m["by_spending_type"]) - num(m[total])) > CENT:
                off.append(f"{m['month']} {field}")
    return not off, f"{len(months)} months add up" if not off else f"off: {off}"


def cut_adds_up(reads: dict) -> tuple[bool, str]:
    body = _body(reads, "budgets.suggestions.cut")
    cut = (body or {}).get("cut")
    if not cut:
        return True, "not on this version"
    taken = sum(num(s.get("cut_amount")) for s in body["suggestions"])
    ok = abs(taken - num(cut["reached"])) <= CENT and abs(num(cut["reached"]) + num(cut["short"]) - num(cut["asked"])) <= CENT
    return ok, f"categories gave {taken}, reached {cut['reached']}, short {cut['short']} of {cut['asked']}"


def shared_purchase_reads_the_same_own_part(reads: dict) -> tuple[bool, str]:
    """A purchase split with a person counts only the person's part, and the
    dashboard, budget against actual and income × consumption agree on it (ADR 0173)."""
    dashboard = _body(reads, "dashboard.spending-by-category")
    budget = _body(reads, "forecast.budget-report")
    consumption = _body(reads, "forecast.income-consumption")
    if not (dashboard and budget and consumption):
        return True, "not on this version"
    name = "Mercado"
    seen: dict[str, Decimal] = {}
    for row in dashboard:
        if row.get("category_name") == name:
            seen["dashboard"] = num(row.get("total"))
    for line in budget["months"][-1]["lines"]:
        if line.get("category_name") == name and line.get("direction", "outflow") != "inflow":
            seen["budget"] = num(line.get("actual"))
    for driver in (consumption.get("comparison") or {}).get("drivers", []):
        if driver.get("name") == name or driver.get("category_name") == name:
            seen["consumption"] = num(driver.get("actual"))
    if len(seen) < 2:
        return True, f"only {sorted(seen)} read it"
    values = set(seen.values())
    return len(values) == 1, ", ".join(f"{k} {v}" for k, v in sorted(seen.items()))


def money_map_agrees_with_income_consumption(reads: dict) -> tuple[bool, str]:
    """The map's nodes add up to its totals and, less what has no category, its income and
    spending are the month's in Income × Consumption (ADR 0223)."""
    body = _body(reads, "reports.money-map")
    other = _body(reads, "forecast.income-consumption")
    if not body or not other:
        return True, "not on this version"
    problems = []
    month = next(m for m in other["months"] if m["month"] == other["month"])
    for group, field in (("income", "income"), ("expenses", "consumption")):
        nodes = [n for n in body["nodes"] if n["group"] == group]
        if abs(sum(num(n["amount"]) for n in nodes) - num(body[group])) > CENT:
            problems.append(f"{group} nodes off")
        filed = sum(num(n["amount"]) for n in nodes if n["key"] != "uncategorized")
        if abs(filed - num(month[field])) > CENT:
            problems.append(f"{group} {filed} != {month[field]}")
    if abs(num(body["income"]) - num(body["expenses"]) - num(body["result"])) > CENT:
        problems.append("result off")
    # The same spending grouped another way (ADR 0226).
    for view in ("types", "natures"):
        grouped = _body(reads, f"reports.money-map.{view}")
        if not grouped:
            continue
        nodes = [n for n in grouped["nodes"] if n["group"] == "expenses"]
        if abs(sum(num(n["amount"]) for n in nodes) - num(body["expenses"])) > CENT:
            problems.append(f"{view} do not add up to the spending")
        if any(abs(sum(num(c["amount"]) for c in n["categories"]) - num(n["amount"])) > CENT for n in nodes):
            problems.append(f"{view}: categories off")
    return not problems, "; ".join(problems) or f"result {body['result']}, surplus {body['surplus']}"


def money_map_reaches_the_cash_plan(reads: dict) -> tuple[bool, str]:
    """The map to the end of the month is what is done plus what is forecast, and
    its bridge ends on the cash plan's result (ADR 0228)."""
    body, done, plan = (_body(reads, name) for name in ("reports.money-map.forecast", "reports.money-map", "forecast.cash-plan"))
    if not body or not body.get("forecast"):
        return True, "not on this version"
    ahead, problems = body["forecast"], []
    for group in ("income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out"):
        nodes = [n for n in body["nodes"] if n["group"] == group]
        if abs(sum(num(n["amount"]) for n in nodes) - num(body[group])) > CENT:
            problems.append(f"{group} nodes off")
        if done and abs(num(body[group]) - num(ahead[group]) - num(done[group])) > CENT:
            problems.append(f"{group} is not done + forecast")
    steps = sum(num(line["amount"]) for line in ahead["bridge"])
    if abs(num(body["result"]) + steps - num(ahead["cash_result"])) > CENT:
        problems.append("bridge off")
    if plan and abs(num(min(plan["months"], key=lambda m: m["month"])["result"]) - num(ahead["cash_result"])) > CENT:
        problems.append("not the cash plan's result")
    lines = ", ".join(f"{line['key']} {line['amount']}" for line in ahead["bridge"])
    return not problems, "; ".join(problems) or f"{body['result']} -> {ahead['cash_result']} ({lines})"


def money_map_people_add_to_the_own_part(reads: dict) -> tuple[bool, str]:
    """With the people in it the map keeps the person's own side as it was, its result differs by
    what was paid back less what was advanced, and its bridge still ends on the cash plan's
    result, with nothing left unexplained that was not before (ADR 0230)."""
    problems, notes = [], []
    for name, own in (("reports.money-map.people", "reports.money-map"), ("reports.money-map.people-forecast", "reports.money-map.forecast")):
        body, mine = _body(reads, name), _body(reads, own)
        if not body or not mine or body.get("scope") != "all":
            return True, "not on this version"
        for group in ("paid_back", "advanced"):
            if abs(sum(num(n["amount"]) for n in body["nodes"] if n["group"] == group) - num(body[group])) > CENT:
                problems.append(f"{group} nodes off")
        if [n for n in body["nodes"] if n["group"] not in ("paid_back", "advanced")] != mine["nodes"]:
            problems.append("the own side moved")
        if abs(num(body["result"]) - num(mine["result"]) - num(body["paid_back"]) + num(body["advanced"])) > CENT:
            problems.append("result off")
        if body.get("forecast"):
            lines = {line["key"]: num(line["amount"]) for line in body["forecast"]["bridge"]}
            before = {line["key"]: num(line["amount"]) for line in mine["forecast"]["bridge"]}
            if abs(num(body["result"]) + sum(lines.values()) - num(body["forecast"]["cash_result"])) > CENT:
                problems.append("bridge off")
            if abs(lines.get("other", 0) - before.get("other", 0)) > CENT:
                problems.append(f"unexplained {lines.get('other', 0)}, was {before.get('other', 0)}")
            notes.append(f"people line {before.get('people', 0)} -> {lines.get('people', 0)}")
        notes.append(f"advanced {body['advanced']}, back {body['paid_back']}")
    return not problems, "; ".join(problems) or "; ".join(notes)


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
    ("allocation: exposure = wealth + the contracts Debts lists", exposure_adds_the_contracts_debts_lists),
    ("money map = income × consumption, nodes add up", money_map_agrees_with_income_consumption),
    ("money map to the end of the month = cash plan, by the bridge", money_map_reaches_the_cash_plan),
    ("money map with the people = the own part + theirs", money_map_people_add_to_the_own_part),
    ("income × consumption: spending types add up to the consumption", spending_types_add_up_to_consumption),
    ("budget vs. actual: spending types add up to the month", budget_types_add_up_to_the_month),
    ("tighter suggestion: the categories' cuts add up to the cut", cut_adds_up),
    ("a purchase split with a person: dashboard, budget and consumption read the same part", shared_purchase_reads_the_same_own_part),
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
