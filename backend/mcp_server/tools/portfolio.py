"""Read tools for the portfolio's Analysis tab (ADR 0133, ADR 0134): what it is
made of, how it did month by month against the CDI, what the assets being
paid off ask for against the liquid reserve, what the holdings paid out
(ADR 0139), and each illiquid asset's own return (ADR 0143). Each calls the service its
route calls, so the assistant sees what the screen shows."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace
from app.services import (
    allocation_target_service,
    asset_income_service,
    illiquid_return_service,
    investment_commitment_service,
    portfolio_analysis_service,
)
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id


@tool(
    name="get_portfolio_allocation",
    description=(
        "The Assets > Analysis tab: what the holdings are worth today by asset class (rf_pos, rf_pre, "
        "rf_inflation, stocks_br, reits_br, stocks_intl, funds, pension, crypto, other) and by liquidity "
        "(liquid, until_maturity, illiquid; any fixed income with a maturity date still ahead is "
        "`until_maturity`, ADR 0152), with each share in percent. `portfolio` is the financial "
        "holdings only; `wealth` adds property, vehicles, things being paid off (in_payment) and the money in "
        "the accounts (`cash`). `exposure` is `wealth` with the assets being paid off valued in full: what was "
        "paid plus what their contracts still owe (`contracts_owed`, the balance the Debts page lists); it "
        "shows the size of what is owned, not net worth, since the balance owed is not taken off (ADR 0141). "
        "A bank reserve (cofrinho) is one of the holdings, liquid rf_pos (ADR 0151). "
        "Values are in `currency`; `unpriced` lists holdings left out for want of an "
        "exchange rate and `unclassified_count` the holdings read as `other` (classify them with "
        "propose_classify_assets). `plan` is the person's target allocation (ADR 0135), when set: each "
        "class's share today against its target, the deviation in percentage points and in money "
        "(positive is above the target) and `out_of_plan` past the tolerance; set it with "
        "propose_set_allocation_targets. Facts, not advice: do not recommend products."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "assets"],
)
async def get_portfolio_allocation(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    result = await portfolio_analysis_service.build_allocation(session, ws_id, currency)
    payload = jsonable_encoder(result)
    targets = await allocation_target_service.get_targets(session, ws_id)
    plan = allocation_target_service.deviation(result, targets)
    payload["plan"] = jsonable_encoder(
        {
            "tolerance_pp": plan.tolerance_pp,
            "rows": plan.rows,
            "out_of_plan_count": plan.out_of_plan_count,
        }
    ) if targets else None
    return payload


@tool(
    name="get_portfolio_monthly_returns",
    description=(
        "The Assets > Analysis tab: the portfolio's time-weighted return in each of the last 3, 6, 12, 24, 36 or 60 "
        "calendar months (the current one up to today, `partial`), next to the CDI's and the difference in "
        "percentage points, over the financial holdings only (no property, vehicle or thing being paid "
        "off, and no holding valued at what was paid into it, such as a fund paid in by capital calls: "
        "`excluded_count` says how many were left out), so money put in or taken out is not counted as gain. "
        "Each month also has the IPCA's change (`ipca`, null until published) and `ipca_excess`; over the "
        "range, `ipca_return`, `real_return` (the return above inflation), `months_above_ipca` of "
        "`months_compared_ipca` (ADR 0142). It is the total return: what the "
        "holdings paid out (dividends, interest on equity, coupons, net of tax; ADR 0139) counts as gain, "
        "and each month's payouts are in `incomes`, the range's in `incomes_total` (money, in the "
        "workspace's currency; list_asset_incomes has each payment). Also the return over the range, the "
        "CDI's over the same months, the portfolio as a share of the CDI (`pct_of_cdi`, 110 is 110% do CDI) "
        "and how many months beat it. Percentages, not money. `cdi_available` false means the index could "
        "not be read; say so rather than compare. Each month reads only the holdings that already had a "
        "value the bank or the market reported (ADR 0222): `coverage_percent` is how much of what was held "
        "that is, by value (one with no value counts at its cost), and `left_out` names the others, with "
        "`first_value_on` (null when it never had one). The answer's `coverage_percent` is the lowest month: "
        "say it when it is well below 100. A month with none measured has no return (null, not 0%). "
        "`observed_from`, when set, is the day the first holding had a value; that month is measured from it "
        "(`measured_from`), against the CDI of the same days and not the month's IPCA. A bank reserve (cofrinho) "
        "takes the account rows linked to it as its money in and out (ADR 0202), each on the day the "
        "bank's balance shows it, up to a week later (ADR 0221); one with none is read "
        "from its balance, where a rise of more than 0.1% in a day counts as a deposit. "
        "`scope` picks what is read: `liquid` (the default, as above), `all` (also properties and "
        "contracts being paid, read from their appraisals) or `illiquid` (only those); a vehicle is in "
        "none, and a holding valued at what was paid into it has no return either way "
        "(get_illiquid_returns has it, ADR 0206)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "enum": list(portfolio_analysis_service.MONTH_RANGES), "default": 12},
            "asset_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "maxItems": 50,
                "description": "Read only these holdings (ids from list_assets); omit for the whole portfolio.",
            },
            "method": {
                "type": "string",
                "enum": ["twr", "mwr"],
                "default": "twr",
                "description": "twr: time-weighted (money put in or taken out is not gain); mwr: money-weighted.",
            },
            "scope": {
                "type": "string",
                "enum": list(portfolio_analysis_service.RETURN_SCOPES),
                "default": "liquid",
                "description": "liquid: the financial holdings; all: those and the illiquid ones; illiquid: only the illiquid ones.",
            },
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_portfolio_monthly_returns(
    *,
    session: AsyncSession,
    ctx: CallContext,
    months: int = 12,
    asset_ids: list[str] | None = None,
    method: str = "twr",
    scope: str = "liquid",
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if scope not in portfolio_analysis_service.RETURN_SCOPES:
        return {"error": f"scope must be one of {portfolio_analysis_service.RETURN_SCOPES}"}
    if int(months) not in portfolio_analysis_service.MONTH_RANGES:
        return {"error": f"months must be one of {portfolio_analysis_service.MONTH_RANGES}"}
    if method not in ("twr", "mwr"):
        return {"error": "method must be twr or mwr"}
    ids: list[uuid.UUID] = []
    for raw in asset_ids or []:
        try:
            ids.append(uuid.UUID(str(raw)))
        except ValueError:
            return {"error": f"not an asset id: {raw}"}
    workspace = await session.get(Workspace, ws_id)
    currency = workspace.default_currency if workspace else "BRL"
    result = await portfolio_analysis_service.build_monthly_returns(
        session, ws_id, ctx.user_id, currency, int(months), asset_ids=ids or None, method=method, scope=scope  # type: ignore[arg-type]
    )
    return jsonable_encoder(result)


@tool(
    name="get_investment_commitments",
    description=(
        "The Assets > Analysis tab, Commitments: what the recurring bills linked to assets (property "
        "bought off-plan, consortium quotas, funds paid in installments) will pay, month by month over the "
        "next 12, 24, 36 or 60 months from this one, in `currency`, with the running total, against the "
        "liquid reserve today (`reserve`: money in the liquid accounts plus holdings that can be sold any "
        "day). `exceeds_reserve_month` is the first month the running total passes the reserve with NO "
        "income counted (the cash plan, get_cash_plan, is the read with income); null when the reserve "
        "covers the range. Per asset: next payment, what falls in the range, what is left to its end "
        "(`remaining`, null with a bill that has no end date, `open_ended`), and `uncovered` (the contract's "
        "total less what was paid and what the bills still pay, for a part no bill schedules yet). Loan "
        "installments are not here (get_debt_overview). Only months with a payment are listed. Facts, not "
        "advice."
    ),
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "enum": list(investment_commitment_service.MONTH_RANGES), "default": 36}
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_investment_commitments(
    *, session: AsyncSession, ctx: CallContext, months: int = 36
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if int(months) not in investment_commitment_service.MONTH_RANGES:
        return {"error": "months must be 12, 24, 36 or 60"}
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    result = jsonable_encoder(
        await investment_commitment_service.build_commitments(session, ws_id, currency, int(months))
    )
    result["items"] = [item for item in result["items"] if float(item["amount"]) != 0]
    return result


@tool(
    name="get_illiquid_returns",
    description=(
        "The Assets > Analysis tab, Illiquid assets' return (ADR 0143): for each property, asset being paid "
        "off (off-plan property, consortium quota) and holding valued at what was paid into it (a fund paid "
        "by capital calls), the return of the money over the time it was held. `paid_in` is everything put "
        "in (the price paid before any linked payment, then each linked payment), `received` what came back "
        "before the end (linked credits, payouts), `value` what it is worth today (`valued_on`: the date of "
        "the last appraisal typed; null when it is valued at what was paid, which makes its own return 0 "
        "until something comes back) or what it was sold for, `result` = value + received - paid_in, and "
        "`return_annual` the money-weighted return a year. `status`: unrealized (nothing came back), partial "
        "(part came back, still held), realized (sold). `cdi` and `ipca` are the index bought with the same "
        "money on the same days and sold for what came back: `value` is what that would be worth at the end, "
        "next to the asset's `value`, with its own `return_annual`; null when the index could not be read or "
        "the asset is not in BRL. A property's return is the property's, its loan not counted. Vehicles and "
        "pension plans are not here. `distributions` counts the payouts the person marked as money back "
        "from the asset (a consortium group paying out when a quota is drawn, ADR 0162; see "
        "get_asset_received) and `group_quotas` is how many quotas the group has in all, when given. "
        "Facts, not advice."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "assets"],
)
async def get_illiquid_returns(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    return jsonable_encoder(await illiquid_return_service.build_illiquid_returns(session, ws_id, currency))


@tool(
    name="list_asset_incomes",
    description=(
        "What the holdings paid out (ADR 0139): dividends (`dividend`), interest on equity (`jcp`), a "
        "fund's income (`income`), a bond's coupon (`coupon`) or amortization (`amortization`), and the tax "
        "withheld on them (`tax`, negative). Each was read from the credit on the account it was paid into, "
        "found by the holding's ticker in the description, so it is the money that arrived; the account "
        "transaction stays income in the cash flow (`transaction_id`). Newest first, in the range given "
        "(the last 12 months by default), optionally of one holding (`asset_id` from list_assets). "
        "`by_asset` is each holding's net total, largest first, and `total` the range's, in `currency`. A "
        "payout the bank credited without the ticker is not here; nothing is typed by hand."
    ),
    parameters={
        "type": "object",
        "properties": {
            "start_date": {"type": "string", "format": "date", "description": "Inclusive (YYYY-MM-DD)"},
            "end_date": {"type": "string", "format": "date", "description": "Inclusive (YYYY-MM-DD)"},
            "asset_id": {"type": "string", "format": "uuid", "description": "One holding, from list_assets"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def list_asset_incomes(
    *,
    session: AsyncSession,
    ctx: CallContext,
    start_date: str | None = None,
    end_date: str | None = None,
    asset_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
        holding = uuid.UUID(asset_id) if asset_id else None
    except ValueError:
        return {"error": "start_date and end_date are YYYY-MM-DD and asset_id a uuid"}
    if start and end and start > end:
        return {"error": "start_date must not be after end_date"}
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    result = jsonable_encoder(
        await asset_income_service.build_incomes(
            session, ws_id, currency, start=start, end=end, asset_id=holding
        )
    )
    limit = max(1, min(int(limit), 200))
    result["has_more"] = len(result["items"]) > limit
    result["items"] = [
        {key: value for key, value in item.items() if value is not None} for item in result["items"][:limit]
    ]
    return result
