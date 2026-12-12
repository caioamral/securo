import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import (
    WorkspaceContext,
    current_workspace,
    current_writable_workspace,
)
from app.models.account import Account
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.transaction import Transaction
from app.services import mortgage_service

router = APIRouter(prefix="/api/mortgage-payments", tags=["mortgage payments"])


class AllocationInput(BaseModel):
    loan_account_id: uuid.UUID
    principal_amount: Decimal = Field(ge=0, decimal_places=2)
    interest_amount: Decimal = Field(ge=0, decimal_places=2)


class AllocationReplace(BaseModel):
    allocations: list[AllocationInput] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_loan_parts(self):
        ids = [row.loan_account_id for row in self.allocations]
        if len(ids) != len(set(ids)):
            raise ValueError("Each loan part can only appear once")
        return self


def _percentage(part: Decimal, total: Decimal) -> float:
    return float(part / total * 100) if total else 0.0


def _allocation_read(row: MortgagePaymentAllocation, loan: Account) -> dict:
    total = row.principal_amount + row.interest_amount
    bank_managed = loan.connection_id is not None
    return {
        "loan_account_id": row.loan_account_id,
        "loan_name": loan.display_name or loan.name,
        "principal_amount": float(row.principal_amount),
        "interest_amount": float(row.interest_amount),
        "payment_amount": float(total),
        "principal_percentage": _percentage(row.principal_amount, total),
        "interest_percentage": _percentage(row.interest_amount, total),
        # The bank reports a connected loan's balance itself, so its principal
        # is never posted here; that is not the same as a pre-snapshot payment.
        "bank_managed": bank_managed,
        "historical": (
            not bank_managed and row.principal_amount > 0 and row.loan_transaction_id is None
        ),
    }


def _payment_read(
    payment: Transaction,
    payment_account: Account,
    rows: list[tuple[MortgagePaymentAllocation, Account]],
) -> dict:
    principal_total = sum((row.principal_amount for row, _ in rows), Decimal("0.00"))
    interest_total = sum((row.interest_amount for row, _ in rows), Decimal("0.00"))
    return {
        "payment_transaction_id": payment.id,
        "payment_amount": float(payment.amount),
        "currency": payment.currency,
        "payment_account_name": payment_account.display_name or payment_account.name,
        "allocations": [_allocation_read(row, loan) for row, loan in rows],
        "principal_total": float(principal_total),
        "interest_total": float(interest_total),
        "principal_percentage": _percentage(principal_total, payment.amount),
        "interest_percentage": _percentage(interest_total, payment.amount),
    }


@router.get("/{payment_id}")
async def get_mortgage_payment_allocations(
    payment_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    payment_row = await mortgage_service.get_payment(session, payment_id, ctx.workspace.id)
    if payment_row is None:
        raise HTTPException(404, "Payment transaction not found")
    payment, payment_account = payment_row
    result = await session.execute(
        select(MortgagePaymentAllocation, Account)
        .join(Account, MortgagePaymentAllocation.loan_account_id == Account.id)
        .where(
            MortgagePaymentAllocation.payment_transaction_id == payment_id,
            MortgagePaymentAllocation.workspace_id == ctx.workspace.id,
        )
        .order_by(Account.name)
    )
    rows = [(allocation, loan) for allocation, loan in result.all()]
    return _payment_read(payment, payment_account, rows)


@router.put("/{payment_id}")
async def replace_mortgage_payment_allocations(
    payment_id: uuid.UUID,
    data: AllocationReplace,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    # Read scalar identifiers before any rollback, which expires session-bound ORM objects.
    workspace_id = ctx.workspace.id
    user_id = ctx.user_id
    primary_currency = ctx.user.primary_currency
    parts = [
        mortgage_service.AllocationPart(
            loan_account_id=row.loan_account_id,
            principal_amount=row.principal_amount,
            interest_amount=row.interest_amount,
        )
        for row in data.allocations
    ]
    try:
        payment, payment_account, rows = await mortgage_service.replace_allocations(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            primary_currency=primary_currency,
            payment_id=payment_id,
            parts=parts,
        )
    except mortgage_service.PaymentNotFound:
        raise HTTPException(404, "Payment transaction not found")
    except mortgage_service.AllocationError as exc:
        raise HTTPException(400, str(exc))
    return _payment_read(payment, payment_account, rows)


@router.delete("/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mortgage_payment_allocations(
    payment_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    try:
        await mortgage_service.clear_allocations(session, ctx.workspace.id, payment_id)
    except mortgage_service.PaymentNotFound:
        raise HTTPException(404, "Payment transaction not found")
