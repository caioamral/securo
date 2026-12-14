"""Every proposal kind the MCP tools return has a card in the chat.

Inside Securo a proposal tool only previews: the person applies it from the
card the frontend draws. A kind the frontend does not know draws no card, and
the assistant asks for a click on a button that is not there. This lives in the
backend suite because a pull request that only adds a tool skips the frontend's.
"""
import inspect
import re
from pathlib import Path

import pytest

# Importing this package registers all tools into mcp_server.registry.REGISTRY.
import mcp_server.tools  # noqa: F401
from mcp_server.registry import REGISTRY

KINDS_FILE = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "agent-proposals.ts"
)


# Kinds with no card in the in-app chat yet: they are applied through an
# external MCP client with `apply=true` (AGENTS.md, budgets and planning).
# Never add a new kind here: draw its card instead. Removing one is welcome.
NO_CARD_YET = frozenset({
    "accept_category_suggestions",
    "classify_assets",
    "clear_loan_payment_splits",
    "close_month",
    "create_loan_account",
    "enable_holding_trade_import",
    "import_transactions",
    "link_asset_recurring",
    "link_asset_transactions",
    "link_recurring_transaction",
    "move_to_next_bill",
    "set_allocation_targets",
    "set_holding_cost",
    "split_loan_payments",
    "unlink_asset_recurring",
    "unlink_asset_transactions",
    "unlink_recurring_transaction",
    "update_category",
    "update_category_group",
    "update_loan_account",
    "update_reconciliation_rule",
})


def _backend_kinds() -> dict[str, set[str]]:
    """{tool name: the kinds its handler spells out}, for every proposal tool."""
    return {
        name: set(re.findall(r'"kind": "(\w+)"', inspect.getsource(tool.handler)))
        for name, tool in REGISTRY.items()
        if tool.is_proposal
    }


def test_every_proposal_tool_spells_out_its_kind():
    """A kind built some other way would slip past the comparison below."""
    kinds = _backend_kinds()
    assert kinds
    assert [name for name, found in kinds.items() if not found] == []


@pytest.mark.skipif(not KINDS_FILE.exists(), reason="needs the frontend sources")
def test_the_frontend_knows_every_proposal_kind():
    block = re.search(
        r"export const PROPOSAL_KINDS = \[(.*?)\] as const", KINDS_FILE.read_text(), re.S
    )
    assert block, "PROPOSAL_KINDS not found in agent-proposals.ts"
    frontend = set(re.findall(r"'(\w+)'", block.group(1)))
    backend = set().union(*_backend_kinds().values())
    assert backend - frontend - NO_CARD_YET == set(), "add a card for these kinds in proposal-card.tsx"


@pytest.mark.skipif(not KINDS_FILE.exists(), reason="needs the frontend sources")
def test_the_kinds_without_a_card_are_still_missing_one():
    """A kind that got its card leaves NO_CARD_YET, so the list only shrinks."""
    block = re.search(
        r"export const PROPOSAL_KINDS = \[(.*?)\] as const", KINDS_FILE.read_text(), re.S
    )
    assert block
    frontend = set(re.findall(r"'(\w+)'", block.group(1)))
    assert NO_CARD_YET & frontend == set()
