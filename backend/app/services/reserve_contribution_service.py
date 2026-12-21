"""What went into each bank reserve (cofrinho), read from its account (ADR 0202).

A reserve is an asset worth what the bank reports (ADR 0151), with no cost:
its gain is unknown. The account it sits beside says what went in and out.
Mercado Pago writes each move as a pair of rows of the same amount on the
same day: one names the reserve ("Dinheiro reservado Casamento", a debit, is
a deposit; "Dinheiro retirado Casamento", a credit, is a withdrawal) and the
other mirrors it without the name. `match` links the named row to the
reserve's asset as a contribution (ADR 0090) and leaves the mirror alone, so
`contributed_amount` is what went in less what came out and the gain is the
value less that.

The descriptions are the bank's: `RESERVE_DESCRIPTION_PATTERNS` holds them
per institution, and only Mercado Pago's are known. The bank is told by the
account's institution, else by the account's own name, else by the
connection's: through an aggregator (MeuPluggy) the institution is the
aggregator and only the account's name says "Mercado Pago". A reserve at another bank
keeps no links unless the person links its rows by hand; adding a bank is one
entry there, with a test, once its statement has been read. A reserve the
person renamed at the bank ("Salário Nov") no longer matches its old rows.

The gain is only as good as the history the account holds: a reserve opened
before the first synced row has deposits nobody linked, and its gain reads
inflated. `match` keeps, in the asset's metadata, whether the gain is
believable (`MEASURED_KEY`); the asset reads with no gain when it is not.
"""

from __future__ import annotations

import logging
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.asset import Asset
from app.models.bank_connection import BankConnection
from app.models.institution import Institution
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

RESERVE_EXTERNAL_PREFIX = "reserve:"
#: Key in `Asset.external_metadata`: False when the linked rows cannot explain
#: the reserve's value, so its gain is not shown.
MEASURED_KEY = "reserve_return_measured"

#: The most a reserve can plausibly earn a month, and lose overall, as a share
#: of what went in. Past either, the account's history misses a move.
MAX_MONTHLY_GAIN = Decimal("0.02")
MAX_LOSS = Decimal("0.005")
_DAYS_PER_MONTH = Decimal("30.44")


@dataclass(frozen=True)
class ReservePattern:
    """How one bank's statement names a move into or out of a reserve."""

    #: A debit whose description is this prefix plus the reserve's name.
    deposit_prefix: str
    #: A credit whose description is this prefix plus the reserve's name.
    withdrawal_prefix: str


#: Keyed by the institution's normalized name (`_normalize`).
RESERVE_DESCRIPTION_PATTERNS: dict[str, ReservePattern] = {
    "mercado pago": ReservePattern(
        deposit_prefix="dinheiro reservado ",
        withdrawal_prefix="dinheiro retirado ",
    ),
}


def is_reserve(asset: Asset) -> bool:
    """Whether the holding is a bank reserve (cofrinho) mirrored as an asset."""
    subtype = (asset.external_metadata or {}).get("subtype")
    return str(subtype or "").strip().upper() == "RESERVE"


def return_unmeasured(asset: Asset) -> bool:
    """Whether `match` found that the reserve's gain cannot be told."""
    return is_reserve(asset) and (asset.external_metadata or {}).get(MEASURED_KEY) is False


def _normalize(text: Optional[str]) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.casefold().split())


def pattern_for(institution_name: Optional[str]) -> Optional[ReservePattern]:
    return RESERVE_DESCRIPTION_PATTERNS.get(_normalize(institution_name))


def reserve_name_in(description: Optional[str], tx_type: str, pattern: ReservePattern) -> Optional[str]:
    """The reserve a row names, normalized, or None when it names none.

    Only a deposit's debit and a withdrawal's credit count: the mirror row
    sometimes carries the name too, on the other side, and is not the move.
    """
    text = _normalize(description) + " "
    prefix = pattern.deposit_prefix if tx_type == "debit" else pattern.withdrawal_prefix
    if not text.startswith(prefix):
        return None
    name = text[len(prefix):].strip()
    return name or None


def measured(contributed: Optional[Decimal], value: Optional[Decimal], first_link: Optional[date], today: date) -> bool:
    """Whether a gain of `value - contributed` is one a reserve can earn."""
    if contributed is None or value is None or first_link is None or contributed <= 0:
        return False
    gain = value - contributed
    months = max(Decimal(max((today - first_link).days, 0)) / _DAYS_PER_MONTH, Decimal("1"))
    return -MAX_LOSS * contributed <= gain <= MAX_MONTHLY_GAIN * months * contributed


async def match(session: AsyncSession, connection: BankConnection) -> int:
    """Link the connection's named reserve rows to their reserves' assets.

    Returns how many rows it linked. A handful of queries whatever the number
    of reserves or rows: the reserves, their balances, one search per account
    whose bank has a pattern, and one date per reserve with links.
    """
    from app.services import asset_contribution_service

    assets = list(
        (
            await session.execute(
                select(Asset).where(
                    Asset.workspace_id == connection.workspace_id,
                    Asset.connection_id == connection.id,
                    Asset.external_id.like(f"{RESERVE_EXTERNAL_PREFIX}%"),
                )
            )
        ).scalars()
    )
    if not assets:
        return 0
    assets_by_key = {asset.external_id: asset for asset in assets if asset.external_id}

    reserves = (
        await session.execute(
            select(
                AccountReservedBalance.external_id,
                AccountReservedBalance.name,
                AccountReservedBalance.currency,
                AccountReservedBalance.amount,
                Account.id,
                Account.external_id,
                Account.name,
                Institution.name,
            )
            .join(Account, Account.id == AccountReservedBalance.account_id)
            .outerjoin(Institution, Institution.id == Account.institution_id)
            .where(Account.connection_id == connection.id)
        )
    ).all()

    # account id -> (pattern, reserve name -> asset); a name two reserves of
    # one account share links nothing.
    wanted: dict[uuid.UUID, tuple[ReservePattern, dict[str, Optional[Asset]]]] = {}
    values: dict[uuid.UUID, Decimal] = {}
    for ext_id, name, currency, amount, account_id, account_ext, account_name, institution in reserves:
        asset = assets_by_key.get(f"{RESERVE_EXTERNAL_PREFIX}{account_ext}:{ext_id}:{currency}")
        if asset is None:
            continue
        values[asset.id] = Decimal(str(amount))
        pattern = (
            pattern_for(institution) or pattern_for(account_name) or pattern_for(connection.institution_name)
        )
        key = _normalize(name)
        if pattern is None or not key:
            continue
        names = wanted.setdefault(account_id, (pattern, {}))[1]
        names[key] = None if key in names else asset

    touched: dict[uuid.UUID, Asset] = {}
    linked = 0
    for account_id, (pattern, names) in wanted.items():
        rows = (
            await session.execute(
                select(Transaction.id, Transaction.description, Transaction.type).where(
                    Transaction.workspace_id == connection.workspace_id,
                    Transaction.account_id == account_id,
                    Transaction.asset_id.is_(None),
                    Transaction.transfer_pair_id.is_(None),
                    or_(
                        func.lower(Transaction.description).like(f"{pattern.deposit_prefix}%"),
                        func.lower(Transaction.description).like(f"{pattern.withdrawal_prefix}%"),
                    ),
                )
            )
        ).all()
        ids_by_asset: dict[uuid.UUID, list[uuid.UUID]] = {}
        for tx_id, description, tx_type in rows:
            name = reserve_name_in(description, tx_type, pattern)
            asset = names.get(name) if name else None
            if asset is not None:
                ids_by_asset.setdefault(asset.id, []).append(tx_id)
                touched[asset.id] = asset
        for asset_id, ids in ids_by_asset.items():
            await session.execute(
                update(Transaction).where(Transaction.id.in_(ids)).values(asset_id=asset_id)
            )
            linked += len(ids)
    for asset in touched.values():
        await asset_contribution_service.refresh(session, asset)

    await _mark_measured(session, assets, values)
    return linked


async def _mark_measured(
    session: AsyncSession, assets: list[Asset], values: dict[uuid.UUID, Decimal]
) -> None:
    linked_assets = [asset for asset in assets if asset.contributed_amount is not None]
    first_links: dict[uuid.UUID, date] = {}
    if linked_assets:
        first_links = {
            asset_id: day
            for asset_id, day in (
                await session.execute(
                    select(Transaction.asset_id, func.min(Transaction.date))
                    .where(Transaction.asset_id.in_([a.id for a in linked_assets]))
                    .group_by(Transaction.asset_id)
                )
            ).all()
        }
    today = app_today()
    for asset in assets:
        metadata = dict(asset.external_metadata or {})
        if asset.contributed_amount is None:
            if MEASURED_KEY in metadata:
                metadata.pop(MEASURED_KEY)
                asset.external_metadata = metadata
            continue
        ok = measured(asset.contributed_amount, values.get(asset.id), first_links.get(asset.id), today)
        if metadata.get(MEASURED_KEY) is not ok:
            metadata[MEASURED_KEY] = ok
            asset.external_metadata = metadata
    await session.flush()


async def safe_match(session: AsyncSession, connection: BankConnection) -> None:
    """`match`, without letting a failure break the sync that called it."""
    try:
        async with session.begin_nested():
            await match(session, connection)
    except Exception:  # noqa: BLE001
        logger.exception("Failed to link reserve moves for connection %s", connection.id)
