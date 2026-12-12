"""Auto-imports all tool modules so they register themselves into the
shared registry on startup.
"""
from mcp_server.tools import (  # noqa: F401
    transactions,
    accounts,
    categories,
    payees,
    budgets,
    reports,
    search,
    aggregate,
    proposals,
    asset_proposals,
    asset_link_proposals,
    loan_proposals,
    knowledge,
    lifecycle,
    groups,
    forecast,
    rules,
    transfers,
    routines,
    planning,
    category_suggestions,
    proposals_planning,
    reimbursements,
    loans,
)
