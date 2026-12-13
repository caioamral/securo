"""The guided trail of a new workspace's first steps (ADR 0104).

Five steps in a fixed order: bring the transactions in, review what the
rules did, create the suggested budget, see the recurring charges, add the
assets. What the rows already show (transactions, a budget, an asset) is read
from them; the two steps that leave no row (the rules reviewed, the insight
seen) and dismissing the trail are kept on `Workspace.onboarding["trail"]`.

Every read here is a handful of aggregate queries over the workspace's own
transactions, bounded by `GROUP_SCAN`: the trail opens on data already in the
database and never waits on a model or a provider.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.category import Category
from app.models.category_suggestion import CategorySuggestion
from app.models.rule import Rule
from app.models.mortgage_payment_allocation import MORTGAGE_PRINCIPAL_SOURCE
from app.models.transaction import Transaction
from app.models.workspace import Workspace

#: The steps whose completion is kept on the workspace, and the dismissal.
MARKS = ("rules", "insight", "dismissed")

#: How many distinct descriptions the grouping reads, most frequent first.
GROUP_SCAN = 300

_DIGITS = re.compile(r"\d")
_SPACES = re.compile(r"\s+")


@dataclass
class UncategorizedGroup:
    #: The description's words without the ones carrying digits (dates,
    #: installments, branch numbers): what the group shares.
    label: str
    #: A regular expression a rule can use: those words in order, anything
    #: between them. Anchored at the start.
    pattern: str
    #: One description of the group as it came from the bank.
    sample: str
    count: int
    #: Sum of the amounts, signed (spending is negative).
    total: Decimal
    #: The category the assistant suggested most for this group's
    #: transactions, when it suggested one.
    suggested_category_id: Optional[uuid.UUID] = None


@dataclass
class CategoryCount:
    category_id: uuid.UUID
    name: str
    count: int


@dataclass
class UncategorizedOverview:
    total: int
    categorized: int
    active_rules: int
    top_categories: list[CategoryCount] = field(default_factory=list)
    groups: list[UncategorizedGroup] = field(default_factory=list)


def group_key(description: str) -> tuple[str, str]:
    """The label and the rule pattern of a description, or empty strings
    when nothing but numbers is left."""
    words = [w for w in _SPACES.split((description or "").strip().upper()) if w and not _DIGITS.search(w)]
    label = " ".join(words)
    if not any(c.isalpha() for c in label):
        return "", ""
    pattern = "^" + ".*".join(re.escape(w) for w in words)
    return label, pattern


def _counted(workspace_id: uuid.UUID):
    """The transactions the trail counts: this workspace's, not ignored, and not an
    opening balance (it is where an account starts, not something to file) nor the
    principal a loan payment's breakdown posts on the loan (ADR 0128: the payment
    is what gets a category)."""
    return (
        Transaction.workspace_id == workspace_id,
        Transaction.is_ignored.is_(False),
        Transaction.source.is_distinct_from("opening_balance"),
        Transaction.source.is_distinct_from(MORTGAGE_PRINCIPAL_SOURCE),
    )


async def uncategorized_overview(
    session: AsyncSession, workspace_id: uuid.UUID, *, limit: int = 10
) -> UncategorizedOverview:
    where = _counted(workspace_id)
    total, categorized = (
        await session.execute(
            select(func.count(Transaction.id), func.count(Transaction.category_id)).where(*where)
        )
    ).one()
    active_rules = (
        await session.execute(
            select(func.count(Rule.id)).where(Rule.workspace_id == workspace_id, Rule.is_active.is_(True))
        )
    ).scalar_one()

    top = (
        await session.execute(
            select(Category.id, Category.name, func.count(Transaction.id).label("n"))
            .join(Category, Category.id == Transaction.category_id)
            .where(*where)
            .group_by(Category.id, Category.name)
            .order_by(func.count(Transaction.id).desc(), Category.name)
            .limit(5)
        )
    ).all()

    rows = (
        await session.execute(
            select(
                Transaction.description,
                func.count(Transaction.id),
                func.sum(case((Transaction.type == "credit", Transaction.amount), else_=-Transaction.amount)),
            )
            .where(*where, Transaction.category_id.is_(None))
            .group_by(Transaction.description)
            .order_by(func.count(Transaction.id).desc(), Transaction.description)
            .limit(GROUP_SCAN)
        )
    ).all()

    merged: dict[str, UncategorizedGroup] = {}
    descriptions_of: dict[str, list[str]] = defaultdict(list)
    for description, count, amount in rows:
        label, pattern = group_key(description)
        if not label:
            continue
        group = merged.get(label)
        if group is None:
            group = merged[label] = UncategorizedGroup(
                label=label, pattern=pattern, sample=description, count=0, total=Decimal("0")
            )
        group.count += count
        group.total += Decimal(amount or 0)
        descriptions_of[label].append(description)

    groups = sorted(merged.values(), key=lambda g: (-g.count, g.label))[:limit]
    await _attach_suggestions(session, workspace_id, groups, descriptions_of)
    return UncategorizedOverview(
        total=total,
        categorized=categorized,
        active_rules=active_rules,
        top_categories=[CategoryCount(category_id=i, name=n, count=c) for i, n, c in top],
        groups=groups,
    )


async def _attach_suggestions(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    groups: list[UncategorizedGroup],
    descriptions_of: dict[str, list[str]],
) -> None:
    """The assistant's pending suggestions for these groups, in one query."""
    label_of = {d: g.label for g in groups for d in descriptions_of[g.label]}
    if not label_of:
        return
    found = (
        await session.execute(
            select(Transaction.description, CategorySuggestion.category_id)
            .join(CategorySuggestion, CategorySuggestion.transaction_id == Transaction.id)
            .where(
                CategorySuggestion.workspace_id == workspace_id,
                CategorySuggestion.status == "pending",
                CategorySuggestion.category_id.is_not(None),
                Transaction.workspace_id == workspace_id,
                Transaction.category_id.is_(None),
                Transaction.description.in_(list(label_of)),
            )
        )
    ).all()
    votes: dict[str, Counter] = defaultdict(Counter)
    for description, category_id in found:
        votes[label_of[description]][category_id] += 1
    for group in groups:
        if votes[group.label]:
            group.suggested_category_id = votes[group.label].most_common(1)[0][0]


# --- Marks --------------------------------------------------------------------------


def marks_of(workspace: Workspace) -> dict[str, str]:
    record = workspace.onboarding if isinstance(workspace.onboarding, dict) else {}
    trail = record.get("trail")
    return {k: v for k, v in trail.items() if k in MARKS and isinstance(v, str)} if isinstance(trail, dict) else {}


async def mark(session: AsyncSession, workspace: Workspace, what: str) -> dict[str, str]:
    """Record a step done (`rules`, `insight`) or the trail dismissed, once:
    the first time is kept."""
    if what not in MARKS:
        raise ValueError(what)
    record = dict(workspace.onboarding) if isinstance(workspace.onboarding, dict) else {}
    trail = dict(record.get("trail") or {}) if isinstance(record.get("trail"), dict) else {}
    trail.setdefault(what, datetime.now(timezone.utc).isoformat())
    record["trail"] = trail
    workspace.onboarding = record
    flag_modified(workspace, "onboarding")
    await session.commit()
    return marks_of(workspace)


# --- The budget step ------------------------------------------------------------------

#: How far back the split between the accounts and the cards is read, as the
#: budgets page does (`budget_report_service.MIX_WINDOW_DAYS`).
MIX_DAYS = 90


@dataclass
class BudgetLine:
    category_id: uuid.UUID
    name: str
    icon: str
    color: str
    #: The monthly average of the months analyzed.
    suggested: Decimal
    #: The part of it paid on a card lately, 0 to 1.
    card_share: Decimal
    accounts_amount: Decimal
    card_amount: Decimal
    #: A cost nobody trims month to month (housing, taxes) or money that is
    #: not spending: proposed switched off.
    flexible: bool
    #: The category already has a budget this month: left out of the batch.
    existing_budget: bool


@dataclass
class BudgetProposal:
    month: str
    months_analyzed: int
    #: The average monthly income of the same months, for the share the
    #: budget takes of it; none when no income came in.
    average_income: Optional[Decimal]
    lines: list[BudgetLine]


async def budget_proposal(session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID) -> BudgetProposal:
    """The budget step: each expense category's monthly average over the last
    three closed months (`get_budget_suggestions`, the same base as budget vs.
    actual), split between the accounts and the cards by how it was paid over
    the last 90 days, plus the income of those months."""
    from datetime import timedelta

    from app.core.app_clock import app_today
    from app.models.account import Account
    from app.services import budget_service
    from app.services._query_filters import is_not_transfer
    from app.services.onboarding_discovery_service import _NOT_FLEXIBLE, _fold

    today = app_today()
    month = today.replace(day=1)
    suggestions = await budget_service.get_budget_suggestions(session, workspace_id, user_id, month=month, months=3)

    since = today - timedelta(days=MIX_DAYS)
    # Grouped by the label: Postgres does not match a second copy of the
    # comparison, whose bound value is another parameter.
    on_card = (Account.type == "credit_card").label("on_card")
    mix_rows = (
        await session.execute(
            select(
                Transaction.category_id,
                on_card,
                func.sum(Transaction.amount),
            )
            .join(Account, Account.id == Transaction.account_id)
            .where(
                *_counted(workspace_id),
                Transaction.category_id.is_not(None),
                Transaction.type == "debit",
                Transaction.date >= since,
            )
            .group_by(Transaction.category_id, on_card)
        )
    ).all()
    spent: dict[uuid.UUID, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for category_id, on_card, total in mix_rows:
        spent[category_id][1 if on_card else 0] += Decimal(total or 0)

    lines: list[BudgetLine] = []
    for s in suggestions.suggestions:
        suggested = Decimal(s.suggested_amount).quantize(Decimal("1"))
        if suggested <= 0:
            continue
        accounts_out, card_out = spent.get(s.category_id, [Decimal("0"), Decimal("0")])
        out = accounts_out + card_out
        share = (card_out / out).quantize(Decimal("0.01")) if out > 0 else Decimal("0")
        card_amount = (suggested * share).quantize(Decimal("1"))
        lines.append(
            BudgetLine(
                category_id=s.category_id,
                name=s.category_name,
                icon=s.category_icon,
                color=s.category_color,
                suggested=suggested,
                card_share=share,
                accounts_amount=suggested - card_amount,
                card_amount=card_amount,
                flexible=_fold(s.category_name) not in _NOT_FLEXIBLE,
                existing_budget=s.existing_budget,
            )
        )
    lines.sort(key=lambda line: (not line.flexible, -line.suggested, line.name))

    average_income: Optional[Decimal] = None
    if suggestions.months_analyzed:
        first = _months_back(month, suggestions.months_analyzed)
        income = (
            await session.execute(
                select(func.sum(Transaction.amount))
                .join(Account, Account.id == Transaction.account_id)
                .where(
                    *_counted(workspace_id),
                    Transaction.type == "credit",
                    Account.type != "credit_card",
                    Transaction.date >= first,
                    Transaction.date < month,
                    is_not_transfer(Transaction.category_id),
                )
            )
        ).scalar_one()
        if income:
            average_income = (Decimal(income) / suggestions.months_analyzed).quantize(Decimal("1"))

    return BudgetProposal(
        month=month.isoformat(),
        months_analyzed=suggestions.months_analyzed,
        average_income=average_income,
        lines=lines,
    )


def _months_back(month, n: int):
    year, index = divmod(month.year * 12 + month.month - 1 - n, 12)
    return month.replace(year=year, month=index + 1)
