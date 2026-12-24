import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.schemas.forecast import (
    BudgetReportCategoryDetail,
    BudgetReportResponse,
    CardRecurringCharge,
    CardRecurringChargesResponse,
    CardRecurringResponse,
    CashflowForecastResponse,
    CashPlanHistoryResponse,
    CashPlanResponse,
    FlowDirectionEnum,
    RecurringDetectionResponse,
)
from app.schemas.debt_overview import DebtOverviewResponse
from app.schemas.free_to_spend import FreeToSpendResponse
from app.schemas.income_consumption import IncomeConsumptionResponse
from app.schemas.card_bills import CardBillsResponse, MoveToNextBillBody, MoveToNextBillOut
from app.schemas.installments import InstallmentOverviewResponse
from app.services import (
    budget_report_service,
    card_bill_report_service,
    cash_plan_history_service,
    cash_plan_service,
    card_recurring_service,
    cashflow_forecast_service,
    debt_overview_service,
    card_recurring_hidden_service,
    card_recurring_merge_service,
    display_name_service,
    free_to_spend_service,
    income_consumption_service,
    installment_overview_service,
    recurring_detector_service,
    recurring_scope_service,
)

from app.core.view_cache import cached_view
from app.services import number_history_service
from app.services.own_share_service import Scope

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


@router.get("/recurring", response_model=RecurringDetectionResponse)
@cached_view
async def get_detected_recurring_transactions(
    min_occurrences: int = Query(2, ge=2, le=20, description="Minimum occurrences to classify as recurring"),
    lookback_days: int = Query(365, ge=30, le=730, description="Number of days to analyze historical stream"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Detect recurring expenses, subscriptions, and periodic income streams using interval clustering."""
    return await recurring_detector_service.detect_recurring_patterns(
        session=session,
        workspace_id=ctx.workspace.id,
        min_occurrences=min_occurrences,
        lookback_days=lookback_days,
    )


@router.get("/card-recurring", response_model=CardRecurringResponse)
@cached_view(toplines=number_history_service.card_recurring_toplines)
async def get_card_recurring(
    scope: Scope = Query("all", description="Whose part is read (ADR 0179): all, mine or others."),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Subscriptions and habits on credit cards over the last 12 months."""
    found = await card_recurring_service.detect_card_recurring(session=session, workspace_id=ctx.workspace.id)
    return await recurring_scope_service.scope_card_recurring(session, ctx.workspace.id, found, scope)


@router.get("/card-recurring/charges", response_model=CardRecurringChargesResponse)
@cached_view
async def get_card_recurring_charges(
    key: str = Query(..., min_length=1, max_length=255, description="The item's key, as card-recurring returns it"),
    scope: Scope = Query("all", description="Whose part is read (ADR 0179): all, mine or others."),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """The purchases one habit or subscription of ``card-recurring`` was read from."""
    found = await card_recurring_service.item_charges(session, ctx.workspace.id, key)
    if found is None:
        raise HTTPException(status_code=404, detail="Item not found")
    currency, charges = found
    charges = await recurring_scope_service.scope_charges(session, ctx.workspace.id, charges, scope)
    return CardRecurringChargesResponse(
        key=key,
        currency=currency,
        charges=[
            CardRecurringCharge(
                id=tx.id, date=tx.date, description=tx.description, amount=value, category_id=tx.category_id
            )
            for tx, value in charges
        ],
    )


@router.get("/installments", response_model=InstallmentOverviewResponse)
@cached_view(toplines=number_history_service.installments_toplines)
async def get_installments(
    scope: Scope = Query("all", description="Whose part is read (ADR 0179): all, mine or others."),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Purchases paid in installments, what they commit in the next months, and loans."""
    found = await installment_overview_service.installment_overview(session=session, workspace_id=ctx.workspace.id)
    return await recurring_scope_service.scope_installments(session, ctx.workspace.id, found, scope)


@router.get("/card-bills", response_model=CardBillsResponse)
@cached_view(toplines=number_history_service.card_bills_toplines)
async def get_card_bills(
    account_id: Optional[uuid.UUID] = Query(None, description="The card opened; default: the first one"),
    due_date: Optional[date] = Query(None, description="The bill opened, by due date; default: the open one"),
    scope: Scope = Query("all", description="Whose part is read (ADR 0179): all, mine or others."),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Each card's bills, and one opened: installments, subscriptions and
    one-off purchases by category, charged and still expected."""
    try:
        return await card_bill_report_service.build_card_bills(
            session=session, workspace_id=ctx.workspace.id, account_id=account_id, due_date=due_date, scope=scope
        )
    except card_bill_report_service.CardNotFound:
        raise HTTPException(status_code=404, detail="Card not found")


@router.post("/card-bills/move-to-next", response_model=MoveToNextBillOut)
async def move_card_purchases_to_next_bill(
    body: MoveToNextBillBody,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """From this card purchase on, the purchases the bank has not linked to a
    bill go to the next bill."""
    try:
        moved, due = await card_bill_report_service.move_to_next_bill(
            session=session, workspace_id=ctx.workspace.id, transaction_id=body.transaction_id
        )
    except card_bill_report_service.NotACardPurchase:
        raise HTTPException(status_code=404, detail="Card purchase not found")
    return MoveToNextBillOut(moved=moved, due_date=due)


@router.get("/cash-plan", response_model=CashPlanResponse)
@cached_view(toplines=number_history_service.cash_plan_toplines)
async def get_cash_plan(
    months: int = Query(6, ge=1, le=36, description="Months ahead, the current one included"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """The money in the accounts day by day and month by month, card bills on their due dates."""
    return await cash_plan_service.build_cash_plan(session=session, workspace_id=ctx.workspace.id, months=months)


@router.get("/cash-plan/history", response_model=CashPlanHistoryResponse)
# Kept, but not worked out again in the background after each change: it reads
# months of movements for a choice a person makes now and then (ADR 0219).
@cached_view(remember=False)
async def get_cash_plan_history(
    months: int = Query(6, ge=1, le=36, description="Months back, not counting the current one"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """The months before this one: the money at the end of each and what came in and went out."""
    return await cash_plan_history_service.build_cash_plan_history(
        session=session, workspace_id=ctx.workspace.id, months=months
    )


@router.get("/debts", response_model=DebtOverviewResponse)
@cached_view(toplines=number_history_service.debt_overview_toplines)
async def get_debt_overview(
    scope: Scope = Query("all", description="Whose part is read (ADR 0180): all, mine or others."),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Everything owed (ADR 0126): loans, revolving card credit and overdraft,
    which cost interest, apart from the card bills and installments still to
    pay, which do not; the monthly cost against the income, and the interest."""
    return await debt_overview_service.build_debt_overview(session, ctx.workspace.id, scope=scope)


@router.get("/free-to-spend", response_model=FreeToSpendResponse)
@cached_view
async def get_free_to_spend(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """What is free to spend until the end of the month (ADR 0085): the money in
    the accounts less the card bills due, the commitments still to come and the
    goals' monthly reserve. Built from the cash plan, on a cash basis."""
    return await free_to_spend_service.build_free_to_spend(session, ctx.workspace.id, ctx.user_id)


@router.get("/income-consumption", response_model=IncomeConsumptionResponse)
@cached_view(toplines=number_history_service.income_consumption_toplines)
async def get_income_consumption(
    month: Optional[date] = Query(None, description="The month to show (any day in it); the last closed month by default."),
    scope: Literal["mine", "all", "others"] = Query(
        "mine", description="Whose part: the person's own, the whole rows, or what is someone else's (ADR 0178)."
    ),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Income against consumption (ADR 0082): the savings rate, the month
    against the average, the net's trend, the months that weigh, and what
    the cards still owe from what was consumed."""
    return await income_consumption_service.build_income_consumption(
        session, ctx.workspace.id, month=month, scope=scope
    )


@router.get("/budget-report", response_model=BudgetReportResponse)
@cached_view(toplines=number_history_service.budget_report_toplines)
async def get_budget_report(
    month: Optional[date] = Query(None, description="The last month shown (any day in it); default: this month"),
    months: int = Query(1, ge=1, le=12, description="Months shown, ending at `month`"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Budgeted against actual by category, split between the accounts and the cards."""
    return await budget_report_service.build_budget_report(
        session=session, workspace_id=ctx.workspace.id, month=month, months=months
    )


@router.get("/budget-report/categories/{category_id}", response_model=BudgetReportCategoryDetail)
@cached_view
async def get_budget_report_category(
    category_id: uuid.UUID,
    month: Optional[date] = Query(None, description="The month opened (any day in it); default: this month"),
    direction: Optional[FlowDirectionEnum] = Query(
        None, description="For a category with separate directions, the side opened; default: outflow"
    ),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """One category of the budget report, opened: the budget, the recurring
    transactions expected, the transactions done and the months before."""
    try:
        return await budget_report_service.build_category_detail(
            session=session, workspace_id=ctx.workspace.id, category_id=category_id, month=month,
            direction=direction,
        )
    except budget_report_service.CategoryNotFound:
        raise HTTPException(status_code=404, detail="Category not found")


@router.get("/cashflow", response_model=CashflowForecastResponse)
@cached_view
async def get_cashflow_forecast(
    horizon_days: int = Query(90, ge=7, le=365, description="Forecast horizon in days (e.g. 30, 60, 90)"),
    include_discretionary: bool = Query(True, description="Include 90-day daily discretionary baseline burn"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Generate day-by-day predictive cashflow simulation and calculate liquidity runway."""
    return await cashflow_forecast_service.generate_cashflow_forecast(
        session=session,
        workspace_id=ctx.workspace.id,
        horizon_days=horizon_days,
        include_discretionary_burn=include_discretionary,
    )


class DisplayNameBody(BaseModel):
    scope: Literal["installment", "card_recurring"]
    key: str = Field(min_length=1, max_length=255)
    # Blank gives the item back the name its statement prints.
    name: Optional[str] = Field(default=None, max_length=120)


class DisplayNameOut(BaseModel):
    scope: str
    key: str
    name: Optional[str] = None


@router.put("/display-names", response_model=DisplayNameOut)
async def put_display_name(
    body: DisplayNameBody,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Name an installment purchase or a card subscription, or clear its name."""
    name = await display_name_service.set_name(
        session, ctx.workspace.id, body.scope, body.key, body.name
    )
    return DisplayNameOut(scope=body.scope, key=body.key, name=name)


class CardRecurringMergeBody(BaseModel):
    # The brand of the habit folded into the other, as card-recurring returns it.
    brand: str = Field(min_length=1, max_length=255)
    # The brand it is counted with; blank undoes the merge.
    into_brand: Optional[str] = Field(default=None, max_length=255)
    # What is counted together: a habit (after the detection) or a subscription (ADR 0205).
    kind: Literal["habit", "subscription"] = "habit"


class CardRecurringMergeOut(BaseModel):
    brand: str
    into_brand: Optional[str] = None


@router.put("/card-recurring/merge", response_model=CardRecurringMergeOut)
async def put_card_recurring_merge(
    body: CardRecurringMergeBody,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Count a card habit or subscription together with another one (ADR 0203, 0205), or undo it."""
    into = await card_recurring_merge_service.set_merge(
        session, ctx.workspace.id, body.brand, body.into_brand, body.kind
    )
    return CardRecurringMergeOut(brand=body.brand, into_brand=into)


class CardRecurringHiddenBody(BaseModel):
    # The keys of the items marked, as card-recurring returns them; several at once so a
    # browser's old list can be sent in one call.
    keys: list[str] = Field(min_length=1, max_length=500)
    # True marks them "not this"; False takes the mark off.
    hidden: bool = True


class CardRecurringHiddenOut(BaseModel):
    keys: list[str]
    hidden: bool


@router.put("/card-recurring/hidden", response_model=CardRecurringHiddenOut)
async def put_card_recurring_hidden(
    body: CardRecurringHiddenBody,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """Mark habits or subscriptions "not this", or undo it (ADR 0210). They stay listed, apart."""
    keys = [k[:255] for k in body.keys]
    done = await card_recurring_hidden_service.set_hidden(session, ctx.workspace.id, keys, body.hidden)
    return CardRecurringHiddenOut(keys=done, hidden=body.hidden)
