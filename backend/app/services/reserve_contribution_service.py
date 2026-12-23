"""What went into each bank reserve (cofrinho), read from its account (ADR 0202).

A reserve is an asset worth what the bank reports (ADR 0151), with no cost:
its gain is unknown. The account it sits beside says what went in and out.
Mercado Pago writes each move as a pair of rows of the same amount on the
same day: one names the reserve ("Dinheiro reservado Casamento", a debit, is
a deposit; "Dinheiro retirado Casamento", a credit, is a withdrawal) and the
other mirrors it, on the other side. `match` links the named row to the
reserve's asset as a contribution (ADR 0090), so `contributed_amount` is what
went in less what came out and the gain is the value less that.

The mirror is the reserve's side of the move, not money of the account, whose
reported balance leaves the reserves out. Counted, it cancels the named row and
every balance walked back from today's is off by what went into the reserves
since. `match` marks it ignored (ADR 0220) and rewrites the account's opening
balance. It marks each mirror once (`MIRROR_KEY` in `raw_data`): one the person
brings back stays.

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
from typing import Any, Optional, Sequence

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
#: Key in `Transaction.raw_data` of a row `match` ignored as a mirror.
MIRROR_KEY = "reserve_mirror"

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


def mirror_name_in(description: Optional[str], tx_type: str, pattern: ReservePattern) -> Optional[str]:
    """The reserve a row would be the mirror of, "" when it names none, or None
    when its wording is not a mirror's.

    A mirror has the move's words on the other side: a deposit's as a credit, a
    withdrawal's as a debit, with the reserve's name or without it.
    """
    text = _normalize(description) + " "
    prefix = pattern.deposit_prefix if tx_type == "credit" else pattern.withdrawal_prefix
    if not text.startswith(prefix):
        return None
    return text[len(prefix):].strip()


def mirrors_of(rows: Sequence[Any], pattern: ReservePattern) -> list[uuid.UUID]:
    """The ids of the rows to ignore as mirrors: for each named row, one row of
    the same day and amount on the other side, the one with its name first,
    else one with none.

    A mirror already dealt with (ignored, or marked by an earlier run and since
    brought back by the person) answers for its named row, so no second row is
    taken for it. A row in a transfer pair or linked to an asset is left alone.
    """
    by_day: dict[tuple[date, Decimal], list[Any]] = {}
    for row in rows:
        by_day.setdefault((row.date, row.amount), []).append(row)

    found: list[uuid.UUID] = []
    for same in by_day.values():
        named: list[tuple[str, str]] = []
        free: list[tuple[str, bool, Any]] = []
        for row in same:
            name = reserve_name_in(row.description, row.type, pattern)
            if name is not None:
                if not row.is_ignored:
                    named.append((row.type, name))
                continue
            mirrored = mirror_name_in(row.description, row.type, pattern)
            if mirrored is None:
                continue
            done = row.is_ignored or (row.raw_data or {}).get(MIRROR_KEY) is True
            if done or (row.asset_id is None and row.transfer_pair_id is None):
                free.append((mirrored, done, row))
        # Dealt with first: a named row takes one of those before a new one.
        free.sort(key=lambda item: (not item[1], str(item[2].id)))
        waiting = sorted(named)
        for by_name in (True, False):
            left = []
            for tx_type, name in waiting:
                wanted = name if by_name else ""
                taken = next((i for i in free if i[2].type != tx_type and i[0] == wanted), None)
                if taken is None:
                    left.append((tx_type, name))
                    continue
                free.remove(taken)
                if not taken[1]:
                    found.append(taken[2].id)
            waiting = left
    return found


def measured(contributed: Optional[Decimal], value: Optional[Decimal], first_link: Optional[date], today: date) -> bool:
    """Whether a gain of `value - contributed` is one a reserve can earn."""
    if contributed is None or value is None or first_link is None or contributed <= 0:
        return False
    gain = value - contributed
    months = max(Decimal(max((today - first_link).days, 0)) / _DAYS_PER_MONTH, Decimal("1"))
    return -MAX_LOSS * contributed <= gain <= MAX_MONTHLY_GAIN * months * contributed


async def match(session: AsyncSession, connection: BankConnection) -> int:
    """Link the connection's named reserve rows to their reserves' assets and
    ignore their mirrors.

    Returns how many rows it linked. A handful of queries whatever the number
    of reserves or rows: the reserves, their balances, one search per account
    whose bank has a pattern, and one date per reserve with links. Only a sync
    that finds a new mirror reads it again and rewrites the opening balance.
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
                select(
                    Transaction.id,
                    Transaction.description,
                    Transaction.type,
                    Transaction.date,
                    Transaction.amount,
                    Transaction.asset_id,
                    Transaction.transfer_pair_id,
                    Transaction.is_ignored,
                    Transaction.raw_data,
                ).where(
                    Transaction.workspace_id == connection.workspace_id,
                    Transaction.account_id == account_id,
                    or_(
                        func.lower(Transaction.description).like(f"{pattern.deposit_prefix.strip()}%"),
                        func.lower(Transaction.description).like(f"{pattern.withdrawal_prefix.strip()}%"),
                    ),
                )
            )
        ).all()
        ids_by_asset: dict[uuid.UUID, list[uuid.UUID]] = {}
        for row in rows:
            if row.asset_id is not None or row.transfer_pair_id is not None:
                continue
            name = reserve_name_in(row.description, row.type, pattern)
            asset = names.get(name) if name else None
            if asset is not None:
                ids_by_asset.setdefault(asset.id, []).append(row.id)
                touched[asset.id] = asset
        for asset_id, ids in ids_by_asset.items():
            await session.execute(
                update(Transaction).where(Transaction.id.in_(ids)).values(asset_id=asset_id)
            )
            linked += len(ids)
        await _ignore_mirrors(session, account_id, mirrors_of(rows, pattern))
    for asset in touched.values():
        await asset_contribution_service.refresh(session, asset)

    await _mark_measured(session, assets, values)
    return linked


async def _ignore_mirrors(session: AsyncSession, account_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
    """Take the mirrors out of the account's sums, and rewrite the opening
    balance that was computed with them in."""
    if not ids:
        return
    from app.services.account_service import sync_opening_balance_for_connected_account

    rows = (await session.execute(select(Transaction).where(Transaction.id.in_(ids)))).scalars()
    for row in rows:
        row.is_ignored = True
        row.raw_data = {**(row.raw_data or {}), MIRROR_KEY: True}
    await session.flush()
    account = await session.get(Account, account_id)
    if account is not None:
        await sync_opening_balance_for_connected_account(session, account)
    logger.info("Ignored %d reserve mirror rows on account %s", len(ids), account_id)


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
