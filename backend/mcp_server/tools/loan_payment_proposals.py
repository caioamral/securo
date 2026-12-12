"""Proposals that split loan payments into principal and interest.

A financing's installments leave a bank account as a plain debit. The app's
transaction form can break one down (`/api/mortgage-payments`): the principal
reduces the loan's debt, the interest (with insurance and fees) stays a cost.
These tools do the same for many payments at once, through
`mortgage_service.replace_allocations`, so the same rules refuse the same
breakdowns: the principal is posted to the loan's ledger only for a payment
after its opening balance, never for a bank-connected loan.

Like every `propose_*` tool they only preview, unless an external client
confirms with `apply=true` (see `proposals.py`).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.user import User
from app.services import account_service, mortgage_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_PAYMENTS = 60
#: How far from an installment's due date a payment may fall and still be it.
_MATCH_DAYS = 20
_CENT = Decimal("0.01")


def _ids(values: list[str] | None) -> tuple[list[uuid.UUID], list[str]]:
    ids: list[uuid.UUID] = []
    bad: list[str] = []
    for raw in values or []:
        try:
            parsed = parse_uuid(raw)
        except (ValueError, AttributeError, TypeError):
            parsed = None
        if parsed is None:
            bad.append(str(raw))
        elif parsed not in ids:
            ids.append(parsed)
    return ids, bad


def _installment_for(rows: list[dict[str, Any]], when: date) -> dict[str, Any] | None:
    """The contract installment whose due date is nearest the payment, if close enough."""
    best = None
    for row in rows:
        gap = abs((row["due_date"] - when).days)
        if gap <= _MATCH_DAYS and (best is None or gap < best[0]):
            best = (gap, row)
    return best[1] if best else None


async def _existing_parts(
    session: AsyncSession, ws_id: uuid.UUID, payment_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(MortgagePaymentAllocation).where(
            MortgagePaymentAllocation.payment_transaction_id == payment_id,
            MortgagePaymentAllocation.workspace_id == ws_id,
        )
    )
    return [
        {
            "loan_account_id": str(row.loan_account_id),
            "principal_amount": float(row.principal_amount),
            "interest_amount": float(row.interest_amount),
        }
        for row in rows.scalars().all()
    ]


@tool(
    name="propose_split_loan_payments",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for splitting loan installments paid from a bank account into "
        "principal (what reduces the debt) and interest (interest, insurance and fees, which "
        "stay a cost), as the transaction form's loan breakdown does. Pass the loan account "
        "(list_accounts, type 'loan') and the payment transactions (the debits on the bank "
        "account; find them with list_transactions). By default each payment is matched to "
        "the contract installment due nearest its date (within 20 days) and takes that "
        "installment's principal from get_loan_schedule, so the loan's contract terms must be "
        "set; the rest of the payment is interest. `principal_amounts` (transaction id -> "
        "amount) gives a payment's principal yourself, for example from the bank's statement, "
        "and is needed when the terms are missing or no installment is near. Each payment's "
        "breakdown is replaced by this one. A payment after the loan's opening balance date "
        "reduces its debt (`reduces_debt_now`); an earlier one is recorded as history, since "
        "the balance already reflects it; a bank-connected loan's balance is never changed. "
        "Nothing is applied while any payment has an error."
    ),
    parameters={
        "type": "object",
        "properties": {
            "loan_account_id": {"type": "string", "format": "uuid"},
            "transaction_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_PAYMENTS,
            },
            "principal_amounts": {
                "type": "object",
                "additionalProperties": {"type": "number", "minimum": 0},
                "description": "Optional principal per payment: transaction id -> amount.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["loan_account_id", "transaction_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "accounts"],
)
async def propose_split_loan_payments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    loan_account_id: str,
    transaction_ids: list[str],
    principal_amounts: dict[str, float] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        loan_id = parse_uuid(loan_account_id)
    except (ValueError, AttributeError, TypeError):
        loan_id = None
    loan = await account_service.get_account(session, loan_id, ws_id) if loan_id else None
    if loan is None or loan.type != "loan":
        return {"error": "loan account not found"}
    ids, bad = _ids(transaction_ids)
    if bad:
        return {"error": f"invalid transaction ids: {', '.join(bad)}"}
    if not ids:
        return {"error": "transaction_ids cannot be empty"}
    if len(ids) > _MAX_PAYMENTS:
        return {"error": f"at most {_MAX_PAYMENTS} payments per call"}

    given: dict[uuid.UUID, Decimal] = {}
    for raw_id, raw_amount in (principal_amounts or {}).items():
        pid, bad_keys = _ids([raw_id])
        if bad_keys:
            return {"error": f"invalid transaction id in principal_amounts: {raw_id}"}
        try:
            amount = Decimal(str(raw_amount)).quantize(_CENT)
        except (InvalidOperation, ValueError):
            return {"error": f"invalid principal for {raw_id}"}
        if amount < 0:
            return {"error": f"principal cannot be negative ({raw_id})"}
        if pid[0] not in ids:
            return {"error": f"principal_amounts names a payment not in transaction_ids: {raw_id}"}
        given[pid[0]] = amount

    # Plain values only: replacing a breakdown rolls the session back, which
    # expires the ORM objects read before it.
    loan_uuid: uuid.UUID = loan.id
    loan_name = loan.display_name or loan.name
    loan_currency = loan.currency
    bank_managed = loan.connection_id is not None
    opening_date = await mortgage_service.opening_balance_date(session, loan)

    schedule = await account_service.get_loan_schedule(session, loan_uuid, ws_id) or {}
    rows = schedule.get("installments") or []

    payments: list[dict[str, Any]] = []
    plan: list[tuple[uuid.UUID, Decimal, Decimal]] = []
    errors = 0
    for pid in ids:
        entry: dict[str, Any] = {"transaction_id": str(pid)}
        row = await mortgage_service.get_payment(session, pid, ws_id)
        if row is None:
            payments.append({**entry, "error": "transaction not found"})
            errors += 1
            continue
        payment, payment_account = row
        amount = Decimal(str(payment.amount))
        entry.update(
            date=payment.date.isoformat(),
            description=payment.description,
            amount=float(amount),
            currency=payment.currency,
            account_name=payment_account.display_name or payment_account.name,
        )
        principal = given.get(pid)
        if principal is None:
            if not rows:
                missing = schedule.get("missing") or []
                entry["error"] = (
                    "the loan's contract terms are not set"
                    + (f" (missing: {', '.join(missing)})" if missing else "")
                    + "; give the principal in principal_amounts"
                )
            else:
                installment = _installment_for(rows, payment.date)
                if installment is None:
                    entry["error"] = (
                        f"no installment due within {_MATCH_DAYS} days of this payment; "
                        "give the principal in principal_amounts"
                    )
                else:
                    principal = Decimal(str(installment["principal"])).quantize(_CENT)
                    entry["installment_number"] = installment["number"]
                    entry["installment_due_date"] = installment["due_date"].isoformat()
            entry["principal_source"] = "schedule"
        else:
            entry["principal_source"] = "given"
        if principal is not None and principal > amount:
            entry["error"] = (
                f"the principal ({principal}) is more than the payment ({amount})"
            )
        if "error" not in entry and principal is not None:
            interest = amount - principal
            part = mortgage_service.AllocationPart(
                loan_account_id=loan_uuid,
                principal_amount=principal,
                interest_amount=interest,
            )
            try:
                await mortgage_service.validate_allocations(
                    session, ws_id, payment, payment_account, [part]
                )
            except mortgage_service.AllocationError as exc:
                entry["error"] = str(exc)
            else:
                entry.update(
                    principal_amount=float(principal),
                    interest_amount=float(interest),
                    reduces_debt_now=mortgage_service.posts_principal(
                        loan, principal, payment.date, opening_date
                    ),
                )
                plan.append((pid, principal, interest))
        existing = await _existing_parts(session, ws_id, pid)
        if existing:
            entry["replaces"] = existing
        if "error" in entry:
            errors += 1
        payments.append(entry)

    principal_total = sum((p for _, p, _ in plan), Decimal("0"))
    reduces = sum(
        (Decimal(str(e["principal_amount"])) for e in payments if e.get("reduces_debt_now")),
        Decimal("0"),
    )
    preview: dict[str, Any] = {
        "kind": "split_loan_payments",
        "loan": {
            "id": str(loan_uuid),
            "name": loan_name,
            "currency": loan_currency,
            "bank_managed": bank_managed,
            "opening_balance_date": opening_date.isoformat() if opening_date else None,
            "current_debt": schedule.get("current_debt"),
        },
        "payments": payments,
        "principal_total": float(principal_total),
        "interest_total": float(sum((i for _, _, i in plan), Decimal("0"))),
        "debt_reduction": float(reduces),
        "error_count": errors,
        "apply_endpoint": "PUT /api/mortgage-payments/{payment_id}",
    }
    if errors:
        preview["error"] = f"{errors} payment(s) cannot be split; nothing is applied"
        return preview
    if _can_apply(ctx, apply):
        user = await session.get(User, ctx.user_id)
        primary = (user.primary_currency if user else None) or loan_currency
        applied = 0
        for pid, principal, interest in plan:
            part = mortgage_service.AllocationPart(
                loan_account_id=loan_uuid,
                principal_amount=principal,
                interest_amount=interest,
            )
            try:
                await mortgage_service.replace_allocations(
                    session,
                    workspace_id=ws_id,
                    user_id=ctx.user_id,
                    primary_currency=primary,
                    payment_id=pid,
                    parts=[part],
                )
            except (mortgage_service.AllocationError, mortgage_service.PaymentNotFound) as exc:
                await session.rollback()
                return {
                    **preview,
                    "applied_count": applied,
                    "error": f"stopped at {pid}: {exc}; the earlier ones were applied",
                }
            applied += 1
        after = await account_service.get_loan_schedule(session, loan_uuid, ws_id) or {}
        return {
            **preview,
            "applied": True,
            "applied_count": applied,
            "current_debt_after": after.get("current_debt"),
        }
    return preview


@tool(
    name="propose_clear_loan_payment_splits",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for removing the principal/interest breakdown of payments, as the "
        "transaction form's 'remove breakdown' does: the payment goes back to a plain debit "
        "and any principal it had posted to a loan's debt is taken back. Pass the payment "
        "transaction ids; ones without a breakdown are listed and skipped."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_PAYMENTS,
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["transaction_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "accounts"],
)
async def propose_clear_loan_payment_splits(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_ids: list[str],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    ids, bad = _ids(transaction_ids)
    if bad:
        return {"error": f"invalid transaction ids: {', '.join(bad)}"}
    if not ids:
        return {"error": "transaction_ids cannot be empty"}
    if len(ids) > _MAX_PAYMENTS:
        return {"error": f"at most {_MAX_PAYMENTS} payments per call"}
    payments: list[dict[str, Any]] = []
    to_clear: list[uuid.UUID] = []
    for pid in ids:
        row = await mortgage_service.get_payment(session, pid, ws_id)
        if row is None:
            return {"error": f"transaction not found: {pid}"}
        payment = row[0]
        existing = await _existing_parts(session, ws_id, pid)
        payments.append(
            {
                "transaction_id": str(pid),
                "date": payment.date.isoformat(),
                "description": payment.description,
                "amount": float(payment.amount),
                "breakdown": existing,
            }
        )
        if existing:
            to_clear.append(pid)
    preview: dict[str, Any] = {
        "kind": "clear_loan_payment_splits",
        "payments": payments,
        "clear_count": len(to_clear),
        "skipped_count": len(ids) - len(to_clear),
        "apply_endpoint": "DELETE /api/mortgage-payments/{payment_id}",
    }
    if not to_clear:
        return {**preview, "error": "none of these payments has a breakdown"}
    if _can_apply(ctx, apply):
        for pid in to_clear:
            await mortgage_service.clear_allocations(session, ws_id, pid)
        return {**preview, "applied": True, "cleared_count": len(to_clear)}
    return preview
