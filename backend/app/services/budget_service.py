import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import select, func, and_, case, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import session_memo
from app.core.app_clock import app_today
from app.models.budget import Budget
from app.models.category import Category
from app.models.category_group import CategoryGroup
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.budget import (
    MAX_BUDGET_AMOUNT,
    BudgetBatchCreate,
    BudgetCreate,
    BudgetRead,
    BudgetSuggestion,
    BudgetSuggestionResponse,
    BudgetUpdate,
    BudgetVsActual,
)
from app.schemas.dashboard import CategoryAverage, CategoryAverageResponse
from app.services.budget_cut_service import apply_cut
from app.services.budget_recurring_service import budget_recurring
from app.services.budget_card_subscription_service import budget_card_subscriptions
from app.services.installment_overview_service import budget_installments
from app.services.viewer_currency import viewer_currency
from app.services._query_filters import (
    counts_as_done,
    is_money_back,
    counts_as_user_pnl,
    counts_as_spending,
    forecast_owner_share_fractions,
    line_category_id,
    line_primary_or_amount,
    money_back_ids,
    owner_split_offset_by_category,
    pnl_direction,
    reporting_date_col,
    user_pnl_parts,
    with_category_lines,
)
from app.services.admin_service import get_credit_card_accounting_mode
from app.services.dashboard_service import (
    _get_forecast_transactions,
    _get_recurring_projections,
)
from app.services.fx_rate_service import convert, has_rate
from app.core.config import get_settings


async def _primary_currency(session: AsyncSession, user_id: uuid.UUID) -> str:
    user = await session.get(User, user_id)
    return user.primary_currency if user else get_settings().default_currency


async def amount_in_currency(
    session: AsyncSession,
    amount: Decimal,
    currency: Optional[str],
    target_currency: str,
    month: date,
) -> Decimal:
    """A budget limit in `target_currency`, at the rate of its month.

    A limit keeps the number and currency it was typed in, so switching the
    display currency and back gives the same number. A row with no currency
    reads as the viewer's own.
    """
    if not currency or currency == target_currency:
        return amount
    converted, _ = await convert(
        session, amount, currency, target_currency, min(month, app_today())
    )
    return converted


async def budget_reads(
    session: AsyncSession,
    budgets: list[Budget],
    user_id: uuid.UUID,
    month: Optional[date] = None,
) -> list[BudgetRead]:
    """Budgets as the API returns them, with `amount_primary` in the viewer's currency.

    Converted at the rate of `month` when one was asked for, the same rate
    the comparison for that month uses, else at each budget's own month.
    """
    primary = await _primary_currency(session, user_id)
    reads = []
    for budget in budgets:
        read = BudgetRead.model_validate(budget)
        read.amount_primary = await amount_in_currency(
            session,
            budget.amount,
            budget.currency,
            primary,
            month.replace(day=1) if month else budget.month,
        )
        reads.append(read)
    return reads


async def _build_budget_map(
    session: AsyncSession, workspace_id: uuid.UUID, month_start: date
) -> dict[str, tuple[Decimal, bool, Optional[str]]]:
    """Build a map of category_id -> (amount, is_recurring, currency) for the given month.

    Resolution order:
    1. Month-specific override (is_recurring=false, month=M) takes priority
    2. Most recent recurring default (is_recurring=true, month<=M) as fallback
    """
    return {
        key: (b.amount, b.is_recurring, b.currency)
        for key, b in (await resolved_budgets(session, workspace_id, month_start)).items()
    }


async def resolved_budgets(
    session: AsyncSession, workspace_id: uuid.UUID, month_start: date
) -> dict[str, Budget]:
    """The budget row each category resolves to in a month, by category id:
    the month's own override, else the latest recurring default.

    Only budgets that follow the category's side (`direction` `auto`); a
    category with separate directions has one per side, in
    :func:`resolved_budgets_by_side` (ADR 0107)."""
    return {
        category_id: b
        for (category_id, direction), b in (await resolved_budgets_by_side(session, workspace_id, month_start)).items()
        if direction == "auto"
    }


async def separate_direction_ids(session: AsyncSession, workspace_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """The workspace's categories that show what came in and what went out
    apart (ADR 0107), read once per session: the cash plan, the budget report
    and Income x Consumption each asked it dozens of times in one request
    (ADR 0194)."""
    kept = session_memo.memo(session, "separate_directions")
    if kept is not None and workspace_id in kept:
        return kept[workspace_id]
    found = frozenset(
        (
            await session.execute(
                select(Category.id).where(
                    Category.workspace_id == workspace_id, Category.separate_directions.is_(True)
                )
            )
        ).scalars()
    )
    if kept is not None:
        kept[workspace_id] = found
    return found


async def budgets_in_effect(
    session: AsyncSession, workspace_id: uuid.UUID, month_start: date
) -> dict[tuple[str, str], Budget]:
    """The budgets the screens read in a month, by (category id, direction),
    as the budgets page does (ADR 0107, ADR 0118): a category with separate
    directions by its `inflow` and `outflow` sides, any other by its `auto`
    budget. A budget on the side its category does not keep (an `auto` left
    on a category that later kept its sides apart) is not one of them."""
    by_side = await resolved_budgets_by_side(session, workspace_id, month_start)
    if not by_side:
        return {}
    separate = {str(c) for c in await separate_direction_ids(session, workspace_id)}
    return {
        (category_id, direction): b
        for (category_id, direction), b in by_side.items()
        if (direction != "auto") == (category_id in separate)
    }


async def resolved_budgets_by_side(
    session: AsyncSession, workspace_id: uuid.UUID, month_start: date
) -> dict[tuple[str, str], Budget]:
    """The budget row each category and side resolves to in a month, by
    (category id, direction): the month's own override, else the latest
    recurring default of that side.

    The workspace's budgets are read once per session and each month is
    resolved from them (``app.core.session_memo``): a view asks for many
    months, and each used to cost two queries."""
    budgets = await _workspace_budgets(session, workspace_id)
    budget_map: dict[tuple[str, str], Budget] = {}

    def key(b: Budget) -> tuple[str, str]:
        return str(b.category_id), b.direction or "auto"

    # The most recent recurring default per category and side, month <= M.
    latest: dict[tuple[str, str], date] = {}
    for b in budgets:
        # A budget without a category never joins in SQL (NULL = NULL is not true).
        if b.is_recurring and b.category_id is not None and b.month <= month_start:
            if key(b) not in latest or b.month > latest[key(b)]:
                latest[key(b)] = b.month
    for b in budgets:
        if b.is_recurring and b.category_id is not None and latest.get(key(b)) == b.month:
            budget_map[key(b)] = b

    # The month's own overrides win over the recurring default.
    for b in budgets:
        if not b.is_recurring and b.month == month_start:
            budget_map[key(b)] = b

    return budget_map


async def _workspace_budgets(session: AsyncSession, workspace_id: uuid.UUID) -> list[Budget]:
    memo = session_memo.memo(session, "budgets")
    if memo is not None and workspace_id in memo:
        return memo[workspace_id]
    rows = list((await session.execute(select(Budget).where(Budget.workspace_id == workspace_id))).scalars().all())
    if memo is not None:
        memo[workspace_id] = rows
    return rows


async def get_budgets(
    session: AsyncSession, workspace_id: uuid.UUID, month: Optional[date] = None
) -> list[Budget]:
    if not month:
        query = select(Budget).where(Budget.workspace_id == workspace_id)
        result = await session.execute(query.order_by(Budget.month.desc()))
        return list(result.scalars().all())

    month_start = month.replace(day=1)

    # Get month-specific overrides
    overrides_result = await session.execute(
        select(Budget).where(
            Budget.workspace_id == workspace_id,
            Budget.is_recurring == False,  # noqa: E712
            Budget.month == month_start,
        )
    )
    overrides = list(overrides_result.scalars().all())
    override_keys = {(str(b.category_id), b.direction) for b in overrides}

    # Get effective recurring defaults for this month
    max_month_subq = (
        select(
            Budget.category_id,
            Budget.direction,
            func.max(Budget.month).label("max_month"),
        )
        .where(
            Budget.workspace_id == workspace_id,
            Budget.is_recurring == True,  # noqa: E712
            Budget.month <= month_start,
        )
        .group_by(Budget.category_id, Budget.direction)
        .subquery()
    )

    recurring_result = await session.execute(
        select(Budget)
        .join(
            max_month_subq,
            and_(
                Budget.category_id == max_month_subq.c.category_id,
                Budget.direction == max_month_subq.c.direction,
                Budget.month == max_month_subq.c.max_month,
            ),
        )
        .where(
            Budget.workspace_id == workspace_id,
            Budget.is_recurring == True,  # noqa: E712
        )
    )
    recurring = [
        b for b in recurring_result.scalars().all()
        if (str(b.category_id), b.direction) not in override_keys
    ]

    return sorted(overrides + recurring, key=lambda b: b.month, reverse=True)


async def get_budget(
    session: AsyncSession, budget_id: uuid.UUID, workspace_id: uuid.UUID
) -> Optional[Budget]:
    result = await session.execute(
        select(Budget).where(Budget.id == budget_id, Budget.workspace_id == workspace_id)
    )
    return result.scalar_one_or_none()


def check_direction(separate_directions: bool, direction: str) -> None:
    """A category with separate directions takes a budget per side; any other
    takes one that follows its side (ADR 0107)."""
    if separate_directions and direction == "auto":
        raise ValueError("Say whether this budget is money to receive (inflow) or to pay (outflow)")
    if not separate_directions and direction != "auto":
        raise ValueError("This category does not keep separate budgets for what comes in and goes out")


async def create_budget(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    data: BudgetCreate,
) -> Budget:
    """Create a budget for a category of the workspace.

    The category is checked here, as the batch does, so an id from another
    workspace or an unknown one fails with a readable error instead of the
    driver's.
    """
    known = (
        await session.execute(
            select(Category.separate_directions).where(
                Category.id == data.category_id,
                Category.workspace_id == workspace_id,
            )
        )
    ).scalar_one_or_none()
    if known is None:
        raise ValueError("Category not found")
    check_direction(known, data.direction)

    budget = Budget(
        user_id=user_id,
        workspace_id=workspace_id,
        category_id=data.category_id,
        amount=data.amount,
        card_amount=data.card_amount,
        currency=await _primary_currency(session, user_id),
        month=data.month.replace(day=1),
        is_recurring=data.is_recurring,
        direction=data.direction,
    )
    session.add(budget)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ValueError("A budget for this category already exists for this month")
    await session.refresh(budget)
    return budget


async def update_budget(
    session: AsyncSession,
    budget_id: uuid.UUID,
    workspace_id: uuid.UUID,
    data: BudgetUpdate,
    user_id: Optional[uuid.UUID] = None,
) -> Optional[Budget]:
    """Change a budget; a new amount is in the editor's currency (`user_id`).

    Without a rate between the budget's currency and the editor's, the editor
    was shown the stored number as it is, so the new amount stays in the
    budget's own currency.
    """
    budget = await get_budget(session, budget_id, workspace_id)
    if not budget:
        return None
    currency = budget.currency
    if data.amount is not None:
        editor_currency = await _primary_currency(session, user_id or budget.user_id)
        month = (data.effective_month or budget.month).replace(day=1)
        if not budget.currency or await has_rate(
            session, budget.currency, editor_currency, min(month, app_today()),
            allow_fetch=False,
        ):
            currency = editor_currency

    if budget.is_recurring and data.effective_month:
        effective = data.effective_month.replace(day=1)
        if effective != budget.month:
            # Create a new recurring record with new effective-from month
            new_budget = Budget(
                user_id=budget.user_id,
                workspace_id=budget.workspace_id,
                category_id=budget.category_id,
                amount=data.amount if data.amount is not None else budget.amount,
                card_amount=data.card_amount if data.card_amount is not None else budget.card_amount,
                currency=currency,
                month=effective,
                is_recurring=True,
                direction=budget.direction,
            )
            if new_budget.card_amount > new_budget.amount:
                if data.card_amount is not None:
                    raise ValueError("The card part cannot be more than the budget")
                new_budget.card_amount = new_budget.amount  # a lower limit lowers its card part
            session.add(new_budget)
            await session.commit()
            await session.refresh(new_budget)
            return new_budget

    # Update in place (non-recurring, or same effective-from month)
    changes = data.model_dump(exclude_unset=True, exclude={"effective_month"})
    amount = changes.get("amount", budget.amount)
    card_amount = changes.get("card_amount", budget.card_amount)
    if card_amount is not None and amount is not None and card_amount > amount:
        if "card_amount" in changes:
            raise ValueError("The card part cannot be more than the budget")
        changes["card_amount"] = amount  # a lower limit lowers its card part
    for key, value in changes.items():
        setattr(budget, key, value)
    budget.currency = currency

    await session.commit()
    await session.refresh(budget)
    return budget


async def delete_budget(
    session: AsyncSession, budget_id: uuid.UUID, workspace_id: uuid.UUID
) -> bool:
    budget = await get_budget(session, budget_id, workspace_id)
    if not budget:
        return False

    await session.delete(budget)
    await session.commit()
    return True


async def _separate_sides(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    category_ids: set[str],
    viewer,
    report_date,
    month: tuple[date, date],
    prev_month: tuple[date, date],
    forecast_transactions: list[Transaction],
    projections: list[dict],
    prev_projections: list[dict],
    primary_currency: str,
) -> dict[tuple[str, str], dict[str, Decimal]]:
    """What came in and what went out of each category with separate
    directions, whole, neither taken off the other (ADR 0107): by
    (category id, `inflow` or `outflow`), the month's and the previous
    month's actual, and each with what is still expected in it (recurring
    transactions and pending or future ones).

    Splits and reimbursements are not taken off here: the category exists
    to show someone else's purchases and their payments both, in full. A
    transfer-like one (money invested and back from investments) counts
    toward no P&L, so the rows are read from the accounts and cards the
    person spends from, never from the investment account on the other leg."""
    from app.models.account import Account

    out: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))

    async def posted(start: date, end: date, label: str) -> None:
        result = await session.execute(
            with_category_lines(
                select(line_category_id(), Transaction.type, func.sum(line_primary_or_amount(viewer)))
                .select_from(Transaction)
            )
            .where(
                Transaction.workspace_id == workspace_id,
                report_date >= start,
                report_date < end,
                report_date <= app_today(),
                counts_as_done(app_today()),
                Transaction.source != "opening_balance",
                Transaction.is_ignored.is_(False),
                line_category_id().in_([uuid.UUID(c) for c in category_ids]),
                Transaction.account_id.in_(
                    select(Account.id).where(
                        Account.workspace_id == workspace_id,
                        Account.type.in_(("checking", "savings", "wallet", "credit_card")),
                    )
                ),
            )
            .group_by(line_category_id(), Transaction.type)
        )
        for category_id, tx_type, total in result.all():
            direction = "inflow" if tx_type == "credit" else "outflow"
            out[(str(category_id), direction)][label] += Decimal(str(total or 0))

    await posted(*month, "actual")
    await posted(*prev_month, "prev")
    for key, values in out.items():
        values["projected"] += values["actual"]
        values["prev_projected"] += values["prev"]

    for items, label, (start, end) in ((projections, "projected", month), (prev_projections, "prev_projected", prev_month)):
        for proj in items:
            if not proj["category_id"] or str(proj["category_id"]) not in category_ids:
                continue
            converted, _ = await convert(session, Decimal(str(proj["amount"])), proj["currency"], primary_currency)
            direction = "inflow" if proj["type"] == "credit" else "outflow"
            out[(str(proj["category_id"]), direction)][label] += converted

    for tx in forecast_transactions:
        tx_day = tx.reporting_date_override or tx.date
        label = "projected" if month[0] <= tx_day < month[1] else "prev_projected"
        direction = "inflow" if tx.type == "credit" else "outflow"
        for part_category_id, _, ratio in user_pnl_parts(tx):
            if part_category_id is None or str(part_category_id) not in category_ids:
                continue
            converted, _ = await convert(
                session, Decimal(str(abs(tx.amount))), tx.currency, primary_currency,
            )
            out[(str(part_category_id), direction)][label] += converted * ratio
    return out


async def get_budget_vs_actual(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
) -> list[BudgetVsActual]:
    if not month:
        month = app_today().replace(day=1)

    month_start = month.replace(day=1)
    if month.month == 12:
        month_end = month.replace(year=month.year + 1, month=1, day=1)
    else:
        month_end = month.replace(month=month.month + 1, day=1)

    # Previous month range
    if month_start.month == 1:
        prev_month_start = month_start.replace(year=month_start.year - 1, month=12)
    else:
        prev_month_start = month_start.replace(month=month_start.month - 1)
    prev_month_end = month_start

    # Get all categories for this workspace with their groups
    cats_result = await session.execute(
        select(Category, CategoryGroup)
        .outerjoin(CategoryGroup, Category.group_id == CategoryGroup.id)
        .where(Category.workspace_id == workspace_id)
    )
    all_categories = cats_result.all()

    if not all_categories:
        return []

    # Get budgets for this month (with recurring resolution)
    budget_map = await _build_budget_map(session, workspace_id, month_start)

    # Viewer's primary currency for FX conversion + reporting mode
    primary_currency = await _primary_currency(session, user_id)
    viewer = await viewer_currency(session, primary_currency)
    accounting_mode = await get_credit_card_accounting_mode(session)
    report_date = reporting_date_col(accounting_mode)

    # Get actual spending by category for this month (exclude transfer pairs)
    # Net spending = Debits - money back (#1177): a credit in an income
    # category is income, not a refund on it
    # Use amount_primary for multi-currency support
    spending_result = await session.execute(
        with_category_lines(
            select(
                line_category_id(),
                func.sum(
                    case(
                        (Transaction.type == "debit", line_primary_or_amount(viewer)),
                        (is_money_back(line_category_id()), -line_primary_or_amount(viewer)),
                        else_=0,
                    )
                ),
            ).select_from(Transaction)
        )
        .where(
            Transaction.workspace_id == workspace_id,
            report_date >= month_start,
            report_date < month_end,
            line_category_id().isnot(None),
            report_date <= app_today(),
            counts_as_done(app_today()),
            counts_as_user_pnl(line_category_id()),
        )
        .group_by(line_category_id())
    )
    # Signed until the offsets are in: a category whose raw net is zero or
    # negative (a payback booked in it) can still end up with spending once
    # a reimbursement offset takes that credit out.
    spending_map: dict[str, Decimal] = {}
    for row in spending_result.all():
        spending_map[str(row[0])] = row[1] or Decimal("0")

    # Subtract non-owner shares of own splits — only the user's share counts.
    own_offset = await owner_split_offset_by_category(
        session, user_id, month_start, month_end,
        use_effective_date=accounting_mode == "accrual",
        primary_currency=primary_currency,
        workspace_id=workspace_id,
    )
    for cat_uuid, total in own_offset.items():
        if cat_uuid is None:
            continue
        cat_id = str(cat_uuid)
        spending_map[cat_id] = spending_map.get(cat_id, Decimal("0")) - Decimal(str(total))

    # Layer in the user's share from group splits — concert tickets
    # paid by a friend are still the user's expense in the budget
    # picture for the matching category. FX-convert per currency to
    # match the rest of the budget (everything else is in primary).
    from app.services._query_filters import (
        resolve_viewer_category_map,
        viewer_shared_spending_by_category,
    )

    shared_by_cat = await viewer_shared_spending_by_category(
        session, user_id, month_start, month_end,
        use_effective_date=accounting_mode == "accrual",
        primary_currency=primary_currency,
        exclude_workspace_id=workspace_id,
    )
    if shared_by_cat:
        shared_cat_map = await resolve_viewer_category_map(
            session, shared_by_cat.keys(), workspace_id
        )
        for cat_uuid, total in shared_by_cat.items():
            mapped_cat = shared_cat_map.get(cat_uuid) if cat_uuid is not None else None
            if mapped_cat is None:
                continue
            cat_id = str(mapped_cat.id)
            spending_map[cat_id] = spending_map.get(cat_id, Decimal("0")) + Decimal(str(total))

    projected_spending_map = dict(spending_map)
    # Every layer is in: a category with more money back than spending has none.
    spending_map = {cat_id: net for cat_id, net in spending_map.items() if net > 0}

    # Add projected recurring transactions for this month (converted to primary currency)
    projections = await _get_recurring_projections(
        session, workspace_id, month_start, month_end, accounting_mode=accounting_mode,
    )
    money_back = await money_back_ids(session, [proj["category_id"] for proj in projections])
    for proj in projections:
        if not proj["category_id"]:
            continue
        if proj["type"] != "debit" and proj["category_id"] not in money_back:
            continue
        cat_id = str(proj["category_id"])
        converted, _ = await convert(
            session, Decimal(str(proj["amount"])), proj["currency"], primary_currency,
        )
        if proj["type"] != "debit":
            converted = -converted
        projected_spending_map[cat_id] = projected_spending_map.get(cat_id, Decimal("0")) + converted

    forecast_transactions = await _get_forecast_transactions(
        session, workspace_id, month_start, month_end,
        range_date_col=report_date,
        pending_card_purchases_done=True,
    )
    forecast_fractions = await forecast_owner_share_fractions(
        session, user_id, forecast_transactions, primary_currency=primary_currency
    )
    for tx in forecast_transactions:
        # A pending refund nets its category, as on the dashboard (#1177).
        parts = [
            (category_id, category, ratio if tx.type == "debit" else -ratio)
            for category_id, category, ratio in user_pnl_parts(tx)
            if category_id is not None and pnl_direction(tx.type, category) == "expense"
        ]
        if not parts:
            continue
        amount = await viewer.convert(
            session, tx.user_id, tx.amount_primary, tx.date,
            currency=tx.currency, amount=tx.amount,
        )
        if amount is not None:
            converted = abs(Decimal(str(amount)))
        else:
            converted, _ = await convert(
                session, Decimal(str(abs(tx.amount))), tx.currency, primary_currency,
            )
        converted *= forecast_fractions.get(tx.id, 1)
        for part_category_id, _, ratio in parts:
            cat_id = str(part_category_id)
            projected_spending_map[cat_id] = projected_spending_map.get(cat_id, Decimal("0")) + converted * ratio
    # A negative owner share can pull a category below zero; like posted
    # spending, a category that ends up nonpositive drops out.
    for cat_id, total in list(projected_spending_map.items()):
        if total <= 0:
            del projected_spending_map[cat_id]

    # Get previous month spending by category (exclude transfer pairs)
    # Net spending = Debits - money back (#1177): a credit in an income
    # category is income, not a refund on it
    # Use amount_primary for multi-currency support
    prev_spending_result = await session.execute(
        with_category_lines(
            select(
                line_category_id(),
                func.sum(
                    case(
                        (Transaction.type == "debit", line_primary_or_amount(viewer)),
                        (is_money_back(line_category_id()), -line_primary_or_amount(viewer)),
                        else_=0,
                    )
                ),
            ).select_from(Transaction)
        )
        .where(
            Transaction.workspace_id == workspace_id,
            report_date >= prev_month_start,
            report_date < prev_month_end,
            line_category_id().isnot(None),
            report_date <= app_today(),
            counts_as_done(app_today()),
            counts_as_user_pnl(line_category_id()),
        )
        .group_by(line_category_id())
    )
    prev_spending_map: dict[str, Decimal] = {}
    for row in prev_spending_result.all():
        prev_spending_map[str(row[0])] = row[1] or Decimal("0")

    prev_own_offset = await owner_split_offset_by_category(
        session, user_id, prev_month_start, prev_month_end,
        use_effective_date=accounting_mode == "accrual",
        primary_currency=primary_currency,
        workspace_id=workspace_id,
    )
    for cat_uuid, total in prev_own_offset.items():
        if cat_uuid is None:
            continue
        cat_id = str(cat_uuid)
        prev_spending_map[cat_id] = prev_spending_map.get(cat_id, Decimal("0")) - Decimal(str(total))

    # Same shared-share layer for the previous month so the trend
    # comparison is apples-to-apples.
    prev_shared_by_cat = await viewer_shared_spending_by_category(
        session, user_id, prev_month_start, prev_month_end,
        use_effective_date=accounting_mode == "accrual",
        primary_currency=primary_currency,
        exclude_workspace_id=workspace_id,
    )
    if prev_shared_by_cat:
        prev_shared_cat_map = await resolve_viewer_category_map(
            session, prev_shared_by_cat.keys(), workspace_id
        )
        for cat_uuid, total in prev_shared_by_cat.items():
            mapped_cat = prev_shared_cat_map.get(cat_uuid) if cat_uuid is not None else None
            if mapped_cat is None:
                continue
            cat_id = str(mapped_cat.id)
            prev_spending_map[cat_id] = prev_spending_map.get(cat_id, Decimal("0")) + Decimal(str(total))

    projected_prev_spending_map = dict(prev_spending_map)
    prev_spending_map = {cat_id: net for cat_id, net in prev_spending_map.items() if net > 0}

    # Add projected recurring transactions for previous month (converted to primary currency)
    prev_projections = await _get_recurring_projections(
        session, workspace_id, prev_month_start, prev_month_end, accounting_mode=accounting_mode,
    )
    money_back = await money_back_ids(session, [proj["category_id"] for proj in prev_projections])
    for proj in prev_projections:
        if not proj["category_id"]:
            continue
        if proj["type"] != "debit" and proj["category_id"] not in money_back:
            continue
        cat_id = str(proj["category_id"])
        converted, _ = await convert(
            session, Decimal(str(proj["amount"])), proj["currency"], primary_currency,
        )
        if proj["type"] != "debit":
            converted = -converted
        projected_prev_spending_map[cat_id] = projected_prev_spending_map.get(cat_id, Decimal("0")) + converted

    prev_forecast_transactions = await _get_forecast_transactions(
        session, workspace_id, prev_month_start, prev_month_end,
        range_date_col=report_date,
        pending_card_purchases_done=True,
    )
    prev_forecast_fractions = await forecast_owner_share_fractions(
        session, user_id, prev_forecast_transactions, primary_currency=primary_currency
    )
    for tx in prev_forecast_transactions:
        # A pending refund nets its category, as on the dashboard (#1177).
        parts = [
            (category_id, category, ratio if tx.type == "debit" else -ratio)
            for category_id, category, ratio in user_pnl_parts(tx)
            if category_id is not None and pnl_direction(tx.type, category) == "expense"
        ]
        if not parts:
            continue
        amount = await viewer.convert(
            session, tx.user_id, tx.amount_primary, tx.date,
            currency=tx.currency, amount=tx.amount,
        )
        if amount is not None:
            converted = abs(Decimal(str(amount)))
        else:
            converted, _ = await convert(
                session, Decimal(str(abs(tx.amount))), tx.currency, primary_currency,
            )
        converted *= prev_forecast_fractions.get(tx.id, 1)
        for part_category_id, _, ratio in parts:
            cat_id = str(part_category_id)
            projected_prev_spending_map[cat_id] = projected_prev_spending_map.get(cat_id, Decimal("0")) + converted * ratio
    # A negative owner share can pull a category below zero; like posted
    # spending, a category that ends up nonpositive drops out.
    for cat_id, total in list(projected_prev_spending_map.items()):
        if total <= 0:
            del projected_prev_spending_map[cat_id]

    separate = {
        str(category.id) for category, _ in all_categories if category.separate_directions and not category.is_ignored
    }
    sides = await _separate_sides(
        session, workspace_id, separate, viewer, report_date,
        (month_start, month_end), (prev_month_start, prev_month_end),
        forecast_transactions + prev_forecast_transactions,
        projections, prev_projections, primary_currency,
    ) if separate else {}
    by_side = await resolved_budgets_by_side(session, workspace_id, month_start)

    comparisons = []
    for category, group in all_categories:
        cat_id = str(category.id)
        if cat_id in separate:
            for direction in ("inflow", "outflow"):
                side = sides.get((cat_id, direction), {})
                row = by_side.get((cat_id, direction))
                side_budget = (
                    await amount_in_currency(session, row.amount, row.currency, primary_currency, month_start)
                    if row is not None else None
                )
                side_actual = side.get("actual", Decimal("0"))
                side_projected = side.get("projected", Decimal("0"))
                side_prev = side.get("prev", Decimal("0"))
                side_prev_projected = side.get("prev_projected", Decimal("0"))
                if not any((side_actual, side_projected, side_prev, side_prev_projected)) and side_budget is None:
                    continue
                comparisons.append(BudgetVsActual(
                    category_id=category.id,
                    category_name=category.name,
                    category_icon=category.icon,
                    category_color=category.color,
                    group_id=group.id if group else None,
                    group_name=group.name if group else None,
                    budget_amount=side_budget,
                    actual_amount=side_actual,
                    projected_amount=side_projected,
                    prev_month_amount=side_prev,
                    projected_prev_month_amount=side_prev_projected,
                    percentage_used=(
                        round(float(side_projected / side_budget * 100), 1) if side_budget else None
                    ),
                    is_recurring=row.is_recurring if row is not None else False,
                    direction=direction,
                    investment=category.treat_as_transfer,
                ))
            continue
        actual = spending_map.get(cat_id, Decimal("0"))
        projected = projected_spending_map.get(cat_id, Decimal("0"))
        prev_actual = prev_spending_map.get(cat_id, Decimal("0"))
        projected_prev = projected_prev_spending_map.get(cat_id, Decimal("0"))
        budget_entry = budget_map.get(cat_id)
        budget_amount = None
        is_recurring = False
        if budget_entry:
            amount, is_recurring, currency = budget_entry
            # Spending is in the viewer's currency, so the limit is too.
            budget_amount = await amount_in_currency(
                session, amount, currency, primary_currency, month_start
            )

        # Skip categories with no spending in either month and no budget
        if actual == 0 and projected == 0 and prev_actual == 0 and projected_prev == 0 and budget_amount is None:
            continue

        percentage = None
        if budget_amount and budget_amount > 0:
            percentage = round(float(projected / budget_amount * 100), 1)

        comparisons.append(BudgetVsActual(
            category_id=category.id,
            category_name=category.name,
            category_icon=category.icon,
            category_color=category.color,
            group_id=group.id if group else None,
            group_name=group.name if group else None,
            budget_amount=budget_amount,
            actual_amount=actual,
            projected_amount=projected,
            prev_month_amount=prev_actual,
            projected_prev_month_amount=projected_prev,
            percentage_used=percentage,
            is_recurring=is_recurring,
        ))

    return sorted(comparisons, key=lambda x: float(x.actual_amount), reverse=True)


def _add_months(d: date, n: int) -> date:
    """First day of the month n months after d (n may be negative)."""
    index = d.year * 12 + d.month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def _window_spending_parts(workspace_id: uuid.UUID, viewer, report_date, window_start: date, window_end: date, today: date):
    """The net amount of a line (spending, less money back) and the rows of a
    window that count as spending: one definition for the budget suggestions and
    the dashboard's category averages."""
    net_expr = case(
        (Transaction.type == "debit", line_primary_or_amount(viewer)),
        (is_money_back(line_category_id()), -line_primary_or_amount(viewer)),
        else_=0,
    )
    window_filters = (
        Transaction.workspace_id == workspace_id,
        report_date >= window_start,
        report_date < window_end,
        report_date <= today,
        line_category_id().isnot(None),
        counts_as_done(today),
        counts_as_user_pnl(line_category_id()),
    )
    return net_expr, window_filters


async def _closed_month_net_spending(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    window_start: date,
    window_end: date,
    today: date,
    viewer,
    primary_currency: str,
    accounting_mode: str,
    report_date,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> tuple[dict[str, Decimal], dict[tuple[str, date], Decimal]]:
    """Net spending per category over ``[window_start, window_end)``: the total
    of the window, and per month (keyed by category and the month's first day).
    Own split shares come off the total and the viewer's shares of other
    people's rows are added to both, except under an account filter, which reads
    the accounts' rows as they are (like the spending by category)."""
    net_expr, window_filters = _window_spending_parts(workspace_id, viewer, report_date, window_start, window_end, today)
    filtered = account_ids is not None
    if account_ids is not None:
        window_filters = (*window_filters, Transaction.account_id.in_(account_ids))

    spending_result = await session.execute(
        with_category_lines(
            select(line_category_id(), func.sum(net_expr)).select_from(Transaction)
        )
        .where(*window_filters)
        .group_by(line_category_id())
    )
    total_by_cat: dict[str, Decimal] = {}
    for cat_uuid, net in spending_result.all():
        total_by_cat[str(cat_uuid)] = net or Decimal("0")

    # Net per category and day in SQL, rolled up to months in Python (SQLite
    # and Postgres do not share a portable month-truncation function). The
    # "has spending" check runs on the month total, so a debit and an equal
    # refund later in the same month leave that month without data.
    daily_result = await session.execute(
        with_category_lines(
            select(line_category_id(), report_date, func.sum(net_expr)).select_from(Transaction)
        )
        .where(*window_filters)
        .group_by(line_category_id(), report_date)
    )
    monthly_net: dict[tuple[str, date], Decimal] = {}
    for cat_uuid, d, net in daily_result.all():
        key = (str(cat_uuid), d.replace(day=1))
        monthly_net[key] = monthly_net.get(key, Decimal("0")) + (net or Decimal("0"))

    own_offset = {} if filtered else await owner_split_offset_by_category(
        session,
        user_id,
        window_start,
        window_end,
        use_effective_date=accounting_mode == "accrual",
        primary_currency=primary_currency,
        workspace_id=workspace_id,
    )
    for cat_uuid, total in own_offset.items():
        if cat_uuid is None:
            continue
        cat_id = str(cat_uuid)
        net = total_by_cat.get(cat_id, Decimal("0")) - Decimal(str(total))
        total_by_cat[cat_id] = net

    from app.services._query_filters import (
        _viewer_shared_filters,
        resolve_viewer_category_map,
        viewer_shares_in_primary,
    )

    shared_where = (
        *_viewer_shared_filters(
            user_id,
            window_start,
            window_end,
            use_effective_date=accounting_mode == "accrual",
            exclude_workspace_id=workspace_id,
        ),
        counts_as_spending(Transaction.category_id),
    )
    shared_by_day_cat = {} if filtered else await viewer_shares_in_primary(
        session,
        (report_date, Transaction.category_id),
        shared_where,
        primary_currency,
        viewer,
    )
    if shared_by_day_cat:
        shared_cat_ids = {
            cat_uuid for (_d, cat_uuid) in shared_by_day_cat if cat_uuid is not None
        }
        sugg_cat_map = await resolve_viewer_category_map(
            session, shared_cat_ids, workspace_id
        )
        for (d, cat_uuid), (_income, expense) in shared_by_day_cat.items():
            if not expense:
                continue
            mapped_cat = sugg_cat_map.get(cat_uuid) if cat_uuid is not None else None
            if mapped_cat is None:
                continue
            cat_id = str(mapped_cat.id)
            total_by_cat[cat_id] = total_by_cat.get(cat_id, Decimal("0")) + expense
            month_start = d.replace(day=1)
            key = (cat_id, month_start)
            monthly_net[key] = monthly_net.get(key, Decimal("0")) + expense
    return total_by_cat, monthly_net


# The dashboard sets each category's spending against its average of the
# closed months before. Fewer months with spending than this is no usual amount.
AVERAGE_MONTHS = 6
AVERAGE_MIN_MONTHS = 3


async def get_category_averages(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> CategoryAverageResponse:
    """Each category's monthly average over the six closed months before
    ``month``, on the base of the budget suggestions (installments and recurring
    charges included, since the month set against it has them too). The average
    is the window's net spending divided by the months analyzed, and is None for
    a category with spending in fewer than three of them. A category with none
    is not listed."""
    today = app_today()
    target = (month or today).replace(day=1)
    analyzed = [
        _add_months(target, -offset)
        for offset in range(1, AVERAGE_MONTHS + 1)
        if _add_months(target, 1 - offset) <= today
    ]
    if not analyzed:
        return CategoryAverageResponse(month=target, months_analyzed=0, items=[])

    primary_currency = await _primary_currency(session, user_id)
    viewer = await viewer_currency(session, primary_currency)
    accounting_mode = await get_credit_card_accounting_mode(session)
    total_by_cat, monthly_net = await _closed_month_net_spending(
        session, workspace_id, user_id,
        window_start=min(analyzed), window_end=_add_months(max(analyzed), 1), today=today,
        viewer=viewer, primary_currency=primary_currency, accounting_mode=accounting_mode,
        report_date=reporting_date_col(accounting_mode), account_ids=account_ids,
    )

    months_with_spend: dict[str, int] = {}
    for (cat_id, _month), net in monthly_net.items():
        if net > 0:
            months_with_spend[cat_id] = months_with_spend.get(cat_id, 0) + 1

    items = []
    for cat_id, count in sorted(months_with_spend.items()):
        average = None
        total = total_by_cat.get(cat_id, Decimal("0"))
        if count >= AVERAGE_MIN_MONTHS and total > 0:
            average = float((total / len(analyzed)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        items.append(CategoryAverage(category_id=cat_id, average=average, months_with_spend=count))
    return CategoryAverageResponse(month=target, months_analyzed=len(analyzed), items=items)


async def get_budget_suggestions(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    months: int = 3,
    cut: Optional[Decimal] = None,
) -> BudgetSuggestionResponse:
    """Suggest budget amounts from average spending over recent months.

    With ``cut``, the suggestions spend that much less a month, taken from the
    cuttable categories first and then the reducible ones (ADR 0123,
    ``budget_cut_service.apply_cut``).

    The window covers the ``months`` calendar months immediately before
    ``month`` (the target month, default: current). Any month that is not
    fully in the past yet is excluded so a partial month never skews the
    average. The suggested amount is the net spending of the window
    divided by the number of analyzed months, using the same base as the
    budget vs. actual comparison (posted PnL transactions, credit card
    accounting mode, split offsets, shared workspace shares, primary
    currency).
    """
    if not month:
        month = app_today().replace(day=1)
    target = month.replace(day=1)
    months = max(1, min(int(months), 24))
    today = app_today()

    analyzed = [
        _add_months(target, -offset)
        for offset in range(1, months + 1)
        if _add_months(_add_months(target, -offset), 1) <= today
    ]
    if not analyzed:
        return BudgetSuggestionResponse(
            month=target, months_requested=months, months_analyzed=0, suggestions=[]
        )

    window_start = min(analyzed)
    window_end = _add_months(max(analyzed), 1)

    primary_currency = await _primary_currency(session, user_id)
    viewer = await viewer_currency(session, primary_currency)
    accounting_mode = await get_credit_card_accounting_mode(session)
    report_date = reporting_date_col(accounting_mode)

    cats_result = await session.execute(
        select(Category, CategoryGroup)
        .outerjoin(CategoryGroup, Category.group_id == CategoryGroup.id)
        .where(Category.workspace_id == workspace_id)
    )
    all_categories = cats_result.all()

    net_expr, window_filters = _window_spending_parts(workspace_id, viewer, report_date, window_start, window_end, today)
    total_by_cat, monthly_net = await _closed_month_net_spending(
        session, workspace_id, user_id, window_start=window_start, window_end=window_end,
        today=today, viewer=viewer, primary_currency=primary_currency,
        accounting_mode=accounting_mode, report_date=report_date,
    )

    # Installments are not averaged: the ones already paid leave the history
    # and the ones due in the month come from what is scheduled (ADR 0102).
    installments = await budget_installments(session, workspace_id, target, viewer.currency, today)
    paid_installments: dict[str, Decimal] = {}
    if installments.row_ids:
        paid_result = await session.execute(
            with_category_lines(
                select(line_category_id(), func.sum(net_expr)).select_from(Transaction)
            )
            .where(*window_filters, Transaction.id.in_(installments.row_ids))
            .group_by(line_category_id())
        )
        for cat_uuid, net in paid_result.all():
            if net and net > 0:
                paid_installments[str(cat_uuid)] = net

    # Registered recurring transactions work the same way (ADR 0105): what they
    # paid leaves the history and what their schedule puts in the month is added.
    # A row is taken out once: an installment row is already out above.
    recurring = await budget_recurring(session, workspace_id, target, viewer.currency, window_start, window_end)
    paid_recurring: dict[str, Decimal] = {}
    # Linked to a schedule, or, with none to link them, standing for one that adds
    # to the month: a detected schedule starts after the payments it came from.
    claimed = Transaction.recurring_transaction_id.is_not(None)
    if recurring.unlinked_ids:
        claimed = or_(claimed, Transaction.id.in_(recurring.unlinked_ids))
    recurring_extra = [claimed, Transaction.type == "debit"]
    if installments.row_ids:
        recurring_extra.append(Transaction.id.not_in(installments.row_ids))
    recurring_result = await session.execute(
        with_category_lines(
            select(line_category_id(), func.sum(net_expr)).select_from(Transaction)
        )
        .where(*window_filters, *recurring_extra)
        .group_by(line_category_id())
    )
    for cat_uuid, net in recurring_result.all():
        if net and net > 0:
            paid_recurring[str(cat_uuid)] = net

    # Subscriptions billed to a card, found by the detection, the same way
    # (ADR 0108): only the ones nothing above already took out.
    taken_ids = set(installments.row_ids) | set(recurring.unlinked_ids)
    subscriptions = await budget_card_subscriptions(
        session, workspace_id, target, viewer.currency, today, taken_ids, recurring.brands
    )
    paid_subscriptions: dict[str, Decimal] = {}
    if subscriptions.row_ids:
        subscription_result = await session.execute(
            with_category_lines(
                select(line_category_id(), func.sum(net_expr)).select_from(Transaction)
            )
            .where(
                *window_filters,
                Transaction.id.in_(subscriptions.row_ids),
                Transaction.type == "debit",
            )
            .group_by(line_category_id())
        )
        for cat_uuid, net in subscription_result.all():
            if net and net > 0:
                paid_subscriptions[str(cat_uuid)] = net

    months_with_data: dict[str, set] = {}
    for (cat_id, month_start), net in monthly_net.items():
        if net > 0:
            months_with_data.setdefault(cat_id, set()).add(month_start)

    budget_map = await _build_budget_map(session, workspace_id, target)
    divisor = Decimal(len(analyzed))

    suggestions = []
    for category, group in all_categories:
        cat_id = str(category.id)
        total = total_by_cat.get(cat_id) or Decimal("0")
        paid = paid_installments.get(cat_id, Decimal("0"))
        paid_rec = paid_recurring.get(cat_id, Decimal("0"))
        paid_sub = paid_subscriptions.get(cat_id, Decimal("0"))
        ahead = installments.month.get(category.id)
        due_rec = recurring.by_category.get(category.id)
        due_sub = subscriptions.by_category.get(category.id)
        variable = (max(total - paid - paid_rec - paid_sub, Decimal("0")) / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        owed = ahead.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if ahead else Decimal("0")
        scheduled = due_rec.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if due_rec else Decimal("0")
        billed = due_sub.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if due_sub else Decimal("0")
        suggested = variable + owed + scheduled + billed
        if suggested <= 0:
            continue
        suggestions.append(BudgetSuggestion(
            category_id=category.id,
            category_name=category.name,
            category_icon=category.icon,
            category_color=category.color,
            group_id=group.id if group else None,
            group_name=group.name if group else None,
            suggested_amount=suggested,
            total_spent=total,
            months_with_data=len(months_with_data.get(cat_id, set())),
            variable_amount=variable,
            installments_amount=owed,
            installments_card_amount=min(ahead.card_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), owed) if ahead else Decimal("0"),
            installments_count=ahead.purchases if ahead else 0,
            has_installment_history=paid > 0,
            recurring_amount=scheduled,
            recurring_card_amount=min(due_rec.card_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), scheduled) if due_rec else Decimal("0"),
            recurring_count=due_rec.count if due_rec else 0,
            has_recurring_history=paid_rec > 0,
            subscriptions_amount=billed,
            subscriptions_count=due_sub.count if due_sub else 0,
            has_subscription_history=paid_sub > 0,
            # Money under a transfer-like or ignored category is not consumption (ADR 0119).
            spending_type=None if category.treat_as_transfer or category.is_ignored else category.spending_type,
        ))

    for s in suggestions:
        s.existing_budget = str(s.category_id) in budget_map
    tighter = apply_cut(suggestions, cut)
    suggestions.sort(key=lambda s: s.suggested_amount, reverse=True)

    return BudgetSuggestionResponse(
        month=target,
        months_requested=months,
        months_analyzed=len(analyzed),
        suggestions=suggestions,
        cut=tighter,
    )


async def create_budgets_batch(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    data: BudgetBatchCreate,
) -> list[Budget]:
    """Create several budgets in one transaction.

    Fails atomically: if any item conflicts with the
    (user, category, month, is_recurring) unique constraint nothing is
    written.
    """
    month = data.month.replace(day=1)
    currency = await _primary_currency(session, user_id)
    seen: set[uuid.UUID] = set()
    seen_sides: set[tuple[uuid.UUID, str]] = set()
    budgets: list[Budget] = []
    for item in data.items:
        if (item.category_id, item.direction) in seen_sides:
            continue
        seen.add(item.category_id)
        seen_sides.add((item.category_id, item.direction))
        budgets.append(
            Budget(
                user_id=user_id,
                workspace_id=workspace_id,
                category_id=item.category_id,
                amount=item.amount,
                card_amount=item.card_amount,
                currency=currency,
                month=month,
                is_recurring=data.is_recurring,
                direction=item.direction,
            )
        )
    if not budgets:
        raise ValueError("No budgets to create")

    separate: dict[uuid.UUID, bool] = {
        category_id: flag
        for category_id, flag in (
            await session.execute(
                select(Category.id, Category.separate_directions).where(
                    Category.workspace_id == workspace_id,
                    Category.id.in_(seen),
                )
            )
        ).all()
    }
    if set(separate) != seen:
        raise ValueError("Category not found")
    for category_id, direction in seen_sides:
        check_direction(separate[category_id], direction)

    session.add_all(budgets)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ValueError(
            "A budget for one of these categories already exists for this month"
        )
    for budget in budgets:
        await session.refresh(budget)
    return budgets


async def copy_monthly_budgets(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    source_month: date,
    target_month: date,
    adjustment_percentage: Decimal = Decimal("0.0"),
    overwrite_existing: bool = False,
) -> list[Budget]:
    """Copy the budgets a source month resolves to into a target month.

    The source is read with the same resolution the budget screen uses
    (month override first, then the latest recurring default), across the
    whole workspace, so inherited recurring amounts are copied and adjusted
    too. Only month-specific overrides are written: recurring defaults are
    never created or changed, so the months after the target keep resolving
    the way they did before the copy.

    A category that already has a budget in the target month is left alone
    unless ``overwrite_existing`` is set. When it is, an existing override is
    updated in place (whoever in the workspace created it) instead of adding
    a second row next to it, and a category whose target month already
    resolves to the copied amount is skipped, so it stays on its recurring
    default. Adjusted amounts round half a cent up, as splits do.
    """
    source_first = source_month.replace(day=1)
    target_first = target_month.replace(day=1)
    if source_first == target_first:
        raise ValueError("source_month and target_month must be different months")

    source_rows = await resolved_budgets_by_side(db, workspace_id, source_first)
    source_map = {k: (b.amount, b.is_recurring, b.currency) for k, b in source_rows.items()}
    target_map = {
        k: (b.amount, b.is_recurring, b.currency)
        for k, b in (await resolved_budgets_by_side(db, workspace_id, target_first)).items()
    }

    overrides_result = await db.execute(
        select(Budget).where(
            Budget.workspace_id == workspace_id,
            Budget.is_recurring == False,  # noqa: E712
            Budget.month == target_first,
        )
    )
    target_overrides: dict[tuple[str, str], list[Budget]] = {}
    for b in overrides_result.scalars().all():
        target_overrides.setdefault((str(b.category_id), b.direction), []).append(b)

    multiplier = Decimal("1.0") + (adjustment_percentage / Decimal("100.0"))
    changed: list[Budget] = []

    # A copy keeps the source limit's currency, so it is the same limit.
    for side_key, (amount, _is_recurring, currency) in source_map.items():
        new_amount = (amount * multiplier).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if new_amount > MAX_BUDGET_AMOUNT:
            raise ValueError("Adjusted budget amount is too large")
        new_card = min(
            (source_rows[side_key].card_amount * multiplier).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            new_amount,
        )
        if side_key in target_map and (
            not overwrite_existing
            or (target_map[side_key][0], target_map[side_key][2]) == (new_amount, currency)
        ):
            continue
        overrides = target_overrides.get(side_key)
        if overrides:
            for override in overrides:
                override.amount = new_amount
                override.card_amount = new_card
                override.currency = currency
                changed.append(override)
        else:
            new_budget = Budget(
                workspace_id=workspace_id,
                user_id=user_id,
                category_id=uuid.UUID(side_key[0]),
                amount=new_amount,
                card_amount=new_card,
                currency=currency,
                month=target_first,
                is_recurring=False,
                direction=side_key[1],
            )
            db.add(new_budget)
            changed.append(new_budget)

    await db.commit()
    for b in changed:
        await db.refresh(b)
    return changed


async def get_budget_rollover_summary(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: date,
) -> dict:
    """End-of-month surplus or deficit per budgeted category.

    ``remaining`` is measured against the projected spend (posted spend plus
    the recurring and planned transactions still due that month), so a month
    in progress or in the future isn't reported as mostly unspent.

    Only categories with a budget that month are included, in the list and in
    the totals: ``net_surplus`` is the headroom left across the budget, not
    the whole month's result, so spending in unbudgeted categories never
    turns it into a deficit.
    """
    vs_actuals = await get_budget_vs_actual(db, workspace_id, user_id, month)
    total_budgeted = Decimal("0.00")
    total_spent = Decimal("0.00")
    total_projected = Decimal("0.00")
    categories_summary = []

    for item in vs_actuals:
        if item.budget_amount is None:
            continue
        budgeted = item.budget_amount
        spent = item.actual_amount
        projected = item.projected_amount
        remaining = budgeted - projected
        total_budgeted += budgeted
        total_spent += spent
        total_projected += projected
        categories_summary.append({
            "category_id": item.category_id,
            "category_name": item.category_name,
            "budgeted": budgeted,
            "actual_spent": spent,
            "projected_spent": projected,
            "remaining": remaining,
            "carryover_eligible": remaining > Decimal("0.00"),
        })

    return {
        "month": month.replace(day=1),
        "total_budgeted": total_budgeted,
        "total_spent": total_spent,
        "total_projected_spent": total_projected,
        "net_surplus": total_budgeted - total_projected,
        "categories": categories_summary,
    }


async def get_multi_month_forecast(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    start_month: date,
    num_months: int = 6,
) -> dict:
    items = []
    m_date = start_month.replace(day=1)

    for _ in range(num_months):
        summary = await get_budget_rollover_summary(db, workspace_id, user_id, m_date)
        items.append({
            "month": m_date,
            "projected_budget": summary["total_budgeted"],
            "projected_spend": summary["total_projected_spent"],
            "projected_variance": summary["net_surplus"],
        })
        if m_date.month == 12:
            m_date = m_date.replace(year=m_date.year + 1, month=1)
        else:
            m_date = m_date.replace(month=m_date.month + 1)

    return {
        "forecast_months": num_months,
        "items": items,
    }
