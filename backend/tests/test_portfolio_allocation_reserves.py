"""A reserve (cofrinho) the person marked as theirs counts in the allocation
analysis as liquid post-fixed fixed income (ADR 0146), and only then."""

from decimal import Decimal

import pytest

from app.services import portfolio_analysis_service, reserved_balance_service
from tests.test_reserved_balance_net_worth import _account, _reserve


def _slice(view, key):
    return next((s for s in view.by_class if s.key == key), None)


@pytest.mark.asyncio
async def test_an_unmarked_reserve_stays_out_of_the_allocation(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace)
    await _reserve(session, test_workspace.id, account.id, "casamento", "Casamento", "63159.61")

    result = await portfolio_analysis_service.build_allocation(session, test_workspace.id, "BRL")

    assert result.reserved_counted == Decimal("0.00")
    assert _slice(result.portfolio, "rf_pos") is None
    assert _slice(result.wealth, "rf_pos") is None


@pytest.mark.asyncio
async def test_marked_reserves_count_as_liquid_rf_pos_and_not_as_cash(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace)
    a = await _reserve(session, test_workspace.id, account.id, "casamento", "Casamento", "63159.61")
    await _reserve(session, test_workspace.id, account.id, "macbook", "Macbook", "100.00")
    await reserved_balance_service.set_counts_in_net_worth(session, test_workspace.id, account.id, a.id, True)

    result = await portfolio_analysis_service.build_allocation(session, test_workspace.id, "BRL")

    assert result.reserved_counted == Decimal("63159.61")
    for view in (result.portfolio, result.wealth, result.exposure):
        rf = _slice(view, "rf_pos")
        assert rf is not None and rf.value == Decimal("63159.61") and rf.count == 1
        liquid = next(s for s in view.by_liquidity if s.key == "liquid")
        assert liquid.value >= Decimal("63159.61")
    # The account's own money is still the only cash.
    assert result.cash == Decimal("2404.66")
    assert _slice(result.wealth, "cash").value == Decimal("2404.66")
