"""The module each MCP tool belongs to (ADR 0005, ADR 0054).

A tool listed here is refused in a workspace that does not have its module,
as the module's HTTP routes answer 404 there. Tools left out serve modules
every workspace keeps (transactions, accounts, categories, reports) or read
across modules, and are not gated.
"""
from __future__ import annotations

from app.services.module_service import ModuleId

TOOL_MODULES: dict[str, ModuleId] = {
    # Budgets
    "get_budget_vs_actual": ModuleId.BUDGETS,
    "list_budgets": ModuleId.BUDGETS,
    "propose_create_budget": ModuleId.BUDGETS,
    "propose_update_budget": ModuleId.BUDGETS,
    "propose_delete_budget": ModuleId.BUDGETS,
    "get_budget_report": ModuleId.BUDGETS,
    "get_budget_category_detail": ModuleId.BUDGETS,
    "get_budget_suggestions": ModuleId.BUDGETS,
    "get_budget_rollover_summary": ModuleId.BUDGETS,
    "get_month_close": ModuleId.BUDGETS,
    # Recurring
    "list_recurring_transactions": ModuleId.RECURRING,
    "get_recurring_subscriptions": ModuleId.RECURRING,
    "get_card_recurring": ModuleId.RECURRING,
    "propose_merge_card_habits": ModuleId.RECURRING,
    "propose_merge_card_subscriptions": ModuleId.RECURRING,
    "propose_create_recurring_transaction": ModuleId.RECURRING,
    "propose_update_recurring_transaction": ModuleId.RECURRING,
    "propose_cancel_recurring_transaction": ModuleId.RECURRING,
    # Goals
    "list_goals": ModuleId.GOALS,
    "propose_create_goal": ModuleId.GOALS,
    "propose_update_goal": ModuleId.GOALS,
    # Payees
    "list_payees": ModuleId.PAYEES,
    "propose_create_payee": ModuleId.PAYEES,
    "propose_update_payee": ModuleId.PAYEES,
    "propose_merge_payees": ModuleId.PAYEES,
    # Rules
    "list_rules": ModuleId.RULES,
    "preview_rule": ModuleId.RULES,
    "propose_create_rule": ModuleId.RULES,
    "propose_update_rule": ModuleId.RULES,
    "propose_delete_rule": ModuleId.RULES,
    "propose_create_payee_rule": ModuleId.RULES,
    "list_category_suggestions": ModuleId.RULES,
    "propose_accept_category_suggestions": ModuleId.RULES,
    # Shared expense groups
    "list_groups": ModuleId.SPLIT_GROUPS,
    "propose_set_person_schedule": ModuleId.SPLIT_GROUPS,
    "propose_add_person": ModuleId.SPLIT_GROUPS,
    "propose_split_with_person": ModuleId.SPLIT_GROUPS,
    "propose_receive_from_person": ModuleId.SPLIT_GROUPS,
    "propose_settle_with_person": ModuleId.SPLIT_GROUPS,
    "get_group_balances": ModuleId.SPLIT_GROUPS,
    "get_people_breakdown": ModuleId.SPLIT_GROUPS,
    "list_group_settlements": ModuleId.SPLIT_GROUPS,
    # Assets
    "list_assets": ModuleId.ASSETS,
    "list_asset_transactions": ModuleId.ASSETS,
    "get_asset_contributions": ModuleId.ASSETS,
    "get_asset_provider_details": ModuleId.ASSETS,
    "get_holding_trade_import_status": ModuleId.ASSETS,
    "propose_enable_holding_trade_import": ModuleId.ASSETS,
    "propose_set_holding_cost": ModuleId.ASSETS,
    "propose_import_b3_statement": ModuleId.ASSETS,
    "get_asset_received": ModuleId.ASSETS,
    "propose_mark_asset_received": ModuleId.ASSETS,
    "propose_classify_assets": ModuleId.ASSETS,
    "get_portfolio_allocation": ModuleId.ASSETS,
    "get_portfolio_monthly_returns": ModuleId.ASSETS,
    "get_investment_commitments": ModuleId.ASSETS,
    "get_illiquid_returns": ModuleId.ASSETS,
    "list_asset_incomes": ModuleId.ASSETS,
    "get_price_history_gaps": ModuleId.ASSETS,
    "propose_fill_price_history": ModuleId.ASSETS,
    "propose_remove_price_history": ModuleId.ASSETS,
    "propose_set_allocation_targets": ModuleId.ASSETS,
    "propose_link_asset_transactions": ModuleId.ASSETS,
    "propose_unlink_asset_transactions": ModuleId.ASSETS,
    "propose_link_asset_recurring": ModuleId.ASSETS,
    "propose_unlink_asset_recurring": ModuleId.ASSETS,
    "get_portfolio_performance": ModuleId.ASSETS,
    # Import
    "propose_import_transactions": ModuleId.IMPORT,
}
