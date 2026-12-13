"""A tighter budget suggestion (ADR 0123): spend ``cut`` less a month, taken
from the most flexible spending first.

The cut comes out of the part of each suggestion that is the average of the
usual spending (``variable_amount``): first from the cuttable categories, down
to zero, then from the reducible ones, down to half. Fixed and essential
variable categories, the untyped ones, and what is already scheduled in the
month (installments, recurring transactions, card subscriptions) are never cut:
a scheduled charge only goes away by being cancelled, so the cut lists the
flexible categories that have one when the goal is not reached. Within a level
the cut is shared in proportion to each category's average.
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal
from typing import Optional

from app.schemas.budget import BudgetCut, BudgetCutCommitment, BudgetSuggestion

CENT = Decimal("0.01")
ZERO = Decimal("0")
# How much of a category's average each level can lose.
LIMITS: dict[str, Decimal] = {"cuttable": Decimal("1"), "reducible": Decimal("0.5")}


def _share(suggestions: list[BudgetSuggestion], room: dict, amount: Decimal) -> Decimal:
    """Take ``amount`` from ``suggestions`` in proportion to their room, in
    cents; returns what was taken."""
    total_room = sum(room.values(), ZERO)
    if total_room <= 0 or amount <= 0:
        return ZERO
    take = min(amount, total_room)
    parts = {
        s.category_id: (room[s.category_id] * take / total_room).quantize(CENT, rounding=ROUND_DOWN)
        for s in suggestions
    }
    # The cents rounding left over go to the categories with the most room left.
    left = take - sum(parts.values(), ZERO)
    for s in sorted(suggestions, key=lambda s: room[s.category_id] - parts[s.category_id], reverse=True):
        if left <= 0:
            break
        if room[s.category_id] - parts[s.category_id] >= CENT:
            parts[s.category_id] += CENT
            left -= CENT
    for s in suggestions:
        s.cut_amount += parts[s.category_id]
        s.suggested_amount -= parts[s.category_id]
    return sum(parts.values(), ZERO)


def apply_cut(suggestions: list[BudgetSuggestion], cut: Optional[Decimal]) -> Optional[BudgetCut]:
    """Lower the suggestions by ``cut`` in place; None when no cut was asked.

    Only the suggestions the person can still accept (no budget yet for the
    month) are cut: an existing budget is not changed by the suggestion."""
    if cut is None or cut <= 0:
        return None
    asked = cut.quantize(CENT)
    open_ = [s for s in suggestions if not s.existing_budget]
    taken: dict[str, Decimal] = {}
    remaining = asked
    for level, limit in LIMITS.items():
        level_rows = [s for s in open_ if s.spending_type == level and s.variable_amount > 0]
        room = {s.category_id: (s.variable_amount * limit).quantize(CENT, rounding=ROUND_DOWN) for s in level_rows}
        taken[level] = _share(level_rows, room, remaining)
        remaining -= taken[level]
    commitments = [
        BudgetCutCommitment(
            category_id=s.category_id,
            category_name=s.category_name,
            spending_type=s.spending_type or "",
            amount=s.recurring_amount + s.subscriptions_amount + s.installments_amount,
        )
        for s in open_
        if s.spending_type in LIMITS and s.recurring_amount + s.subscriptions_amount + s.installments_amount > 0
    ] if remaining > 0 else []
    commitments.sort(key=lambda c: c.amount, reverse=True)
    return BudgetCut(
        asked=asked,
        reached=asked - remaining,
        from_cuttable=taken["cuttable"],
        from_reducible=taken["reducible"],
        short=remaining,
        commitments=commitments,
    )
