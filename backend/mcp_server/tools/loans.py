"""Read tools for loans: the contract schedule and how a payment split into principal and interest."""
from __future__ import annotations

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import mortgage_payments
from app.models.account import Account
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.services import account_service, mortgage_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id


@tool(
    name="get_loan_schedule",
    description=(
        "A loan account's contract schedule next to what its ledger says is owed (the Loans "
        "screen). `configured` is false until the contract terms are set, and `missing` lists "
        "what is lacking. Otherwise: `monthly_payment`, `next_payment`, `remaining_payments`, "
        "`scheduled_balance` (what the contract expects to be owed now), `ahead_by` (positive "
        "when less is owed than expected), `total_interest`, `total_paid`, `payoff_date` and "
        "`projected_payoff_date`. `index` is the contract's correction index (tr, ipca, incc, "
        "igpm, other) and `index_correction` the part of the debt above the schedule it "
        "accounts for: on an indexed contract a negative `ahead_by` is the correction, not a "
        "payment behind. `current_debt` is the ledger's balance. The month-by-month "
        "`installments` (number, due_date, payment, interest, principal, balance) come only "
        "with `include_installments`, `from_number` and `limit` page through them. "
        "Account ids come from list_accounts (type 'loan')."
    ),
    parameters={
        "type": "object",
        "properties": {
            "account_id": {"type": "string", "format": "uuid"},
            "include_installments": {"type": "boolean", "default": False},
            "from_number": {"type": "integer", "minimum": 1, "default": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 600, "default": 60},
        },
        "required": ["account_id"],
        "additionalProperties": False,
    },
    tags=["read", "accounts"],
)
async def get_loan_schedule(
    *,
    session: AsyncSession,
    ctx: CallContext,
    account_id: str,
    include_installments: bool = False,
    from_number: int = 1,
    limit: int = 60,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    aid = parse_uuid(account_id)
    schedule = await account_service.get_loan_schedule(session, aid, ws_id) if aid else None
    if schedule is None:
        return {"error": "loan account not found"}
    rows = schedule.pop("installments", [])
    out = jsonable_encoder(schedule)
    if include_installments:
        start = max(1, int(from_number))
        page = [r for r in rows if r["number"] >= start][: max(1, min(int(limit), 600))]
        out["installments"] = jsonable_encoder(page)
        out["installments_total"] = len(rows)
    return out


@tool(
    name="get_mortgage_payment_breakdown",
    description=(
        "How one payment from a bank account was split between loans: for each loan account the "
        "`principal_amount` that reduced the debt and the `interest_amount`, with totals and "
        "percentages. Pass the id of the payment transaction (the debit on the bank account). "
        "`allocations` is empty when the payment has no breakdown."
    ),
    parameters={
        "type": "object",
        "properties": {"payment_transaction_id": {"type": "string", "format": "uuid"}},
        "required": ["payment_transaction_id"],
        "additionalProperties": False,
    },
    tags=["read", "accounts"],
)
async def get_mortgage_payment_breakdown(
    *, session: AsyncSession, ctx: CallContext, payment_transaction_id: str
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    pid = parse_uuid(payment_transaction_id)
    row = await mortgage_service.get_payment(session, pid, ws_id) if pid else None
    if row is None:
        return {"error": "payment transaction not found"}
    payment, payment_account = row
    result = await session.execute(
        select(MortgagePaymentAllocation, Account)
        .join(Account, MortgagePaymentAllocation.loan_account_id == Account.id)
        .where(
            MortgagePaymentAllocation.payment_transaction_id == pid,
            MortgagePaymentAllocation.workspace_id == ws_id,
        )
        .order_by(Account.name)
    )
    rows = [(allocation, loan) for allocation, loan in result.all()]
    return jsonable_encoder(mortgage_payments._payment_read(payment, payment_account, rows))
