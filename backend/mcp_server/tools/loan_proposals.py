"""Proposals for loan accounts: a financing with its contract terms and the property or
vehicle it is secured against.

The fields are the ones the account form already has (`AccountCreate`,
`AccountUpdate`): the amount owed, the contract terms the schedule is computed
from (`loan_schedule.py`) and `secured_asset_id`. They go through
`account_service`, so the same rules refuse the same changes.

Like every `propose_*` tool they only preview, unless an external client
confirms with `apply=true` (see `proposals.py`).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, get_args

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.currency import parse_supported_currency
from app.core.money import bounded_money
from app.models.account import Account
from app.models.asset import LOAN_COLLATERAL_TYPES, Asset
from app.schemas.account import (
    AccountCreate,
    AccountUpdate,
    LoanAmortization,
    LoanIndex,
    LoanKind,
    LoanRatePeriod,
)
from app.services import account_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_LOAN_KINDS = list(get_args(LoanKind))
_RATE_PERIODS = list(get_args(LoanRatePeriod))
_AMORTIZATIONS = list(get_args(LoanAmortization))
_INDEXES = list(get_args(LoanIndex))
_TERM_FIELDS = (
    "loan_kind",
    "loan_original_amount",
    "loan_interest_rate",
    "loan_rate_period",
    "loan_term_months",
    "loan_first_payment_date",
    "loan_amortization",
    "loan_index",
)

_TERMS_SCHEMA: dict[str, Any] = {
    "loan_kind": {"type": "string", "enum": _LOAN_KINDS},
    "loan_original_amount": {
        "type": "number",
        "exclusiveMinimum": 0,
        "description": "The amount financed when the contract was signed.",
    },
    "loan_interest_rate": {
        "type": "number",
        "minimum": 0,
        "maximum": 100,
        "description": "The rate in percent, per loan_rate_period (e.g. 9.5 for 9.5% a year).",
    },
    "loan_rate_period": {"type": "string", "enum": _RATE_PERIODS},
    "loan_term_months": {"type": "integer", "minimum": 1, "maximum": 600},
    "loan_first_payment_date": {"type": "string", "format": "date"},
    "loan_amortization": {
        "type": "string",
        "enum": _AMORTIZATIONS,
        "description": "price: equal payments (Tabela Price); sac: equal principal (SAC).",
    },
    "loan_index": {
        "type": "string",
        "enum": _INDEXES,
        "description": (
            "The index the lender corrects the balance by (TR, IPCA, INCC, IGP-M or other), "
            "when the contract has one. Not computed: it tells the schedule that a balance "
            "above it is the correction, not a payment behind."
        ),
    },
}

_TERMS_HELP = (
    "The contract terms, all optional, are what the Loans screen computes the schedule "
    "from (get_loan_schedule): loan_kind (mortgage, auto, personal, student, other), "
    "loan_original_amount (what was financed), loan_interest_rate in percent with "
    "loan_rate_period (monthly, yearly_effective, yearly_nominal), loan_term_months, "
    "loan_first_payment_date, loan_amortization (price or sac) and loan_index, the "
    "monetary correction index if the contract has one (tr, ipca, incc, igpm, other). "
    "secured_asset_id is the property "
    "or vehicle the loan is secured against (asset type real_estate, pre_construction or "
    "vehicle); the asset then shows what is still owed and its equity (list_assets)."
)


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number")
    dec = Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{field} must be finite")
    return dec


def _terms(raw: dict[str, Any]) -> dict[str, Any]:
    """The contract terms given, checked and typed as the account columns take them."""
    out: dict[str, Any] = {}
    for field in _TERM_FIELDS:
        value = raw.get(field)
        if value is None:
            continue
        if field == "loan_kind" and value not in _LOAN_KINDS:
            raise ValueError(f"loan_kind must be one of: {', '.join(_LOAN_KINDS)}")
        if field == "loan_rate_period" and value not in _RATE_PERIODS:
            raise ValueError(f"loan_rate_period must be one of: {', '.join(_RATE_PERIODS)}")
        if field == "loan_amortization" and value not in _AMORTIZATIONS:
            raise ValueError(f"loan_amortization must be one of: {', '.join(_AMORTIZATIONS)}")
        if field == "loan_index" and value not in _INDEXES:
            raise ValueError(f"loan_index must be one of: {', '.join(_INDEXES)}")
        if field == "loan_original_amount":
            value = bounded_money(_decimal(value, field), field)
        elif field == "loan_interest_rate":
            value = _decimal(value, field)
            if value < 0 or value > 100:
                raise ValueError("loan_interest_rate must be between 0 and 100")
        elif field == "loan_term_months":
            if isinstance(value, bool) or int(value) != value or not 1 <= int(value) <= 600:
                raise ValueError("loan_term_months must be a whole number from 1 to 600")
            value = int(value)
        elif field == "loan_first_payment_date":
            parsed = parse_date(value)
            if parsed is None:
                raise ValueError("loan_first_payment_date cannot be empty")
            value = parsed
        out[field] = value
    return out


def _jsonable(values: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in values.items():
        if isinstance(value, Decimal):
            out[key] = float(value)
        elif isinstance(value, date):
            out[key] = value.isoformat()
        elif isinstance(value, uuid.UUID):
            out[key] = str(value)
        else:
            out[key] = value
    return out


async def _collateral(
    session: AsyncSession, ws_id: uuid.UUID, asset_id: str
) -> tuple[Asset | None, str | None]:
    try:
        aid = parse_uuid(asset_id)
    except (ValueError, AttributeError, TypeError):
        aid = None
    asset = (
        await session.scalar(select(Asset).where(Asset.id == aid, Asset.workspace_id == ws_id))
        if aid
        else None
    )
    if asset is None:
        return None, "secured asset not found"
    if asset.type not in LOAN_COLLATERAL_TYPES:
        return None, (
            "a loan can only be secured against a property or vehicle "
            f"(asset type {', '.join(sorted(LOAN_COLLATERAL_TYPES))}); this asset is "
            f"'{asset.type}'"
        )
    return asset, None


async def _loan_snapshot(session: AsyncSession, account: Account) -> dict[str, Any]:
    serialized = await account_service.get_account_with_balances(
        session, account.id, account.workspace_id
    )
    secured_name = None
    if account.secured_asset_id is not None:
        secured_name = await session.scalar(
            select(Asset.name).where(Asset.id == account.secured_asset_id)
        )
    return {
        "id": str(account.id),
        "name": account.name,
        "type": account.type,
        "currency": account.currency,
        "is_connected": account.connection_id is not None,
        "current_balance": num(serialized.get("current_balance") if serialized else None),
        "secured_asset_id": str(account.secured_asset_id) if account.secured_asset_id else None,
        "secured_asset_name": secured_name,
        **_jsonable({field: getattr(account, field) for field in _TERM_FIELDS}),
    }


@tool(
    name="propose_create_loan_account",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for creating a manual loan account: a financing (a house, an "
        "apartment, a car) or any other loan. outstanding_balance is what is still owed, "
        "as a positive number, on outstanding_balance_date (default today); the account "
        "shows it as debt. "
    )
    + _TERMS_HELP
    + " Warns about an account with the same name and currency without blocking.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 255},
            "currency": {"type": "string", "pattern": "^[A-Za-z]{3}$"},
            "outstanding_balance": {"type": "number", "minimum": 0},
            "outstanding_balance_date": {"type": "string", "format": "date"},
            "secured_asset_id": {"type": "string", "format": "uuid"},
            **_TERMS_SCHEMA,
            "apply": _APPLY_FIELD,
        },
        "required": ["name", "currency", "outstanding_balance"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "accounts"],
)
async def propose_create_loan_account(
    *,
    session: AsyncSession,
    ctx: CallContext,
    name: str,
    currency: str,
    outstanding_balance: float,
    outstanding_balance_date: str | None = None,
    secured_asset_id: str | None = None,
    apply: bool = False,
    **terms: Any,
) -> dict[str, Any]:
    cleaned = (name or "").strip()
    if not cleaned:
        return {"error": "name is required"}
    if len(cleaned) > 255:
        return {"error": "name must be at most 255 characters"}
    unknown = set(terms) - set(_TERM_FIELDS)
    if unknown:
        return {"error": f"unknown fields: {', '.join(sorted(unknown))}"}
    try:
        norm_currency = parse_supported_currency(currency.strip().upper())
        balance = _decimal(outstanding_balance, "outstanding_balance")
        if balance < 0:
            raise ValueError("outstanding_balance cannot be negative; enter what is owed")
        balance = bounded_money(balance, "outstanding_balance", allow_zero=True)
        balance_date = parse_date(outstanding_balance_date) if outstanding_balance_date else None
        parsed_terms = _terms(terms)
    except (ValueError, ArithmeticError) as exc:
        return {"error": str(exc)}
    if balance == 0 and balance_date is not None:
        return {"error": "outstanding_balance_date requires a non-zero outstanding_balance"}

    ws_id = await resolve_workspace_id(session, ctx)
    secured: Asset | None = None
    if secured_asset_id:
        secured, error = await _collateral(session, ws_id, secured_asset_id)
        if error:
            return {"error": error}

    collision = await session.scalar(
        select(Account).where(
            Account.workspace_id == ws_id,
            func.lower(Account.name) == cleaned.lower(),
            Account.currency == norm_currency,
        )
    )
    effective_date = (balance_date or app_today()) if balance != 0 else None
    proposed: dict[str, Any] = {
        "name": cleaned,
        "type": "loan",
        "currency": norm_currency,
        "outstanding_balance": float(balance),
        "outstanding_balance_date": effective_date.isoformat() if effective_date else None,
        **_jsonable(parsed_terms),
    }
    if secured is not None:
        proposed["secured_asset_id"] = str(secured.id)
        proposed["secured_asset_name"] = secured.name
    preview: dict[str, Any] = {
        "kind": "create_loan_account",
        "proposed": proposed,
        **(
            {"name_collision": {"id": str(collision.id), "name": collision.name}}
            if collision is not None
            else {}
        ),
        "apply_endpoint": "POST /api/accounts",
    }

    if _can_apply(ctx, apply):
        try:
            created = await account_service.create_account(
                session,
                ws_id,
                ctx.user_id,
                AccountCreate(
                    name=cleaned,
                    type="loan",
                    currency=norm_currency,
                    balance=balance,
                    balance_date=effective_date,
                    secured_asset_id=secured.id if secured else None,
                    **parsed_terms,
                ),
            )
        except (ValueError, ValidationError) as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        return {**preview, "applied": True, "id": str(created.id)}
    return preview


@tool(
    name="propose_update_loan_account",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for updating a loan account: its name, what is owed "
        "(outstanding_balance and outstanding_balance_date, manual accounts only), the "
        "contract terms or the asset it is secured against (secured_asset_id, '' to "
        "unlink). A bank-connected loan takes the contract terms and the secured asset; "
        "its balance comes from the sync. Pass only what changes. "
    )
    + _TERMS_HELP
    + " Account ids come from list_accounts (type 'loan').",
    parameters={
        "type": "object",
        "properties": {
            "account_id": {"type": "string", "format": "uuid"},
            "name": {"type": "string", "minLength": 1, "maxLength": 255},
            "outstanding_balance": {"type": "number", "minimum": 0},
            "outstanding_balance_date": {"type": "string", "format": "date"},
            "secured_asset_id": {
                "type": "string",
                "description": "Asset UUID, or empty string '' to unlink the asset",
            },
            **_TERMS_SCHEMA,
            "apply": _APPLY_FIELD,
        },
        "required": ["account_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "accounts"],
)
async def propose_update_loan_account(
    *,
    session: AsyncSession,
    ctx: CallContext,
    account_id: str,
    name: str | None = None,
    outstanding_balance: float | None = None,
    outstanding_balance_date: str | None = None,
    secured_asset_id: str | None = None,
    apply: bool = False,
    **terms: Any,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        aid = parse_uuid(account_id)
    except (ValueError, AttributeError, TypeError):
        aid = None
    account = await account_service.get_account(session, aid, ws_id) if aid else None
    if account is None:
        return {"error": "account not found"}
    if account.type != "loan":
        return {"error": f"this tool only edits loan accounts; this one is '{account.type}'"}
    if account.is_closed:
        return {"error": "closed accounts cannot be edited"}
    unknown = set(terms) - set(_TERM_FIELDS)
    if unknown:
        return {"error": f"unknown fields: {', '.join(sorted(unknown))}"}
    connected = account.connection_id is not None

    update: dict[str, Any] = {}
    labels: dict[str, Any] = {}
    try:
        if name is not None:
            cleaned = name.strip()
            if not cleaned:
                return {"error": "name cannot be empty"}
            if len(cleaned) > 255:
                return {"error": "name must be at most 255 characters"}
            if cleaned != account.name:
                if connected:
                    update["display_name"] = cleaned
                else:
                    update["name"] = cleaned
        if outstanding_balance is not None or outstanding_balance_date is not None:
            if connected:
                return {
                    "error": (
                        "a bank-connected loan's balance comes from the sync; only its "
                        "contract terms and secured asset can be set"
                    )
                }
            if outstanding_balance is not None:
                balance = _decimal(outstanding_balance, "outstanding_balance")
                if balance < 0:
                    raise ValueError("outstanding_balance cannot be negative; enter what is owed")
                balance = bounded_money(balance, "outstanding_balance", allow_zero=True)
                if balance != account.balance:
                    update["balance"] = balance
            if outstanding_balance_date is not None:
                parsed = parse_date(outstanding_balance_date)
                if parsed is None:
                    return {"error": "outstanding_balance_date cannot be empty"}
                update["balance_date"] = parsed
                if "balance" not in update:
                    update["balance"] = account.balance
        for field, value in _terms(terms).items():
            if value != getattr(account, field):
                update[field] = value
    except (ValueError, ArithmeticError) as exc:
        return {"error": str(exc)}

    if secured_asset_id is not None:
        if secured_asset_id == "":
            if account.secured_asset_id is not None:
                update["secured_asset_id"] = None
                labels["secured_asset"] = None
        else:
            secured, error = await _collateral(session, ws_id, secured_asset_id)
            if error:
                return {"error": error}
            assert secured is not None
            if secured.id != account.secured_asset_id:
                update["secured_asset_id"] = secured.id
                labels["secured_asset"] = secured.name

    if not update:
        return {"error": "no changes provided"}

    preview: dict[str, Any] = {
        "kind": "update_loan_account",
        "target": await _loan_snapshot(session, account),
        "changes": _jsonable(update),
        **({"change_labels": labels} if labels else {}),
        "apply_endpoint": f"PATCH /api/accounts/{account.id}",
    }
    if _can_apply(ctx, apply):
        try:
            updated = await account_service.update_account(
                session, account.id, ws_id, AccountUpdate(**update)
            )
        except (ValueError, ValidationError) as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        if updated is None:
            return {**preview, "error": "account not found"}
        return {**preview, "applied": True, "id": str(updated.id)}
    return preview
