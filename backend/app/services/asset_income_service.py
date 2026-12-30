"""What each holding paid out, read from the account it paid into (ADR 0139).

A broker credits a dividend, interest on equity (JCP), a fund's income or a
bond's coupon to the investment account, with the holding's ticker in the
description: "JUROS S/ CAPITAL - À VISTA s/ ITAUUNIBANCOPN N1 - ITUB4",
"CUPOM - DEB VAMOS LOCAÇÃO - Venc.: 2031-10-15 VAMO34". `match` finds those
rows and links each to its holding in `asset_incomes`; the tax withheld on a
payment, a debit that names the same holding ("IRRF - DEB VAMOS ... VAMO34"),
is linked too, as a negative amount, so what a holding paid reads net.

The transaction is not touched: it stays in its account's balance and keeps
counting as income. The link only says which holding the money came from, so
the holding shows its payouts and the portfolio's return counts them
(`portfolio_performance_service`, a payout is money taken out of the holding).

A row is linked by `match` only when its description names a payout and
exactly one holding's ticker; anything less is left alone. What no ticker
names, a consortium group's distribution when one of its quotas is drawn, is
marked by the person: `mark_received` links a credit to the asset as a
`distribution` (ADR 0162), and `match` never touches those rows.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

SOURCE_ACCOUNT = "account"
#: A credit the person marked as money back from an asset (ADR 0162).
SOURCE_MANUAL = "manual"
KIND_DISTRIBUTION = "distribution"

#: The kinds a row can be, in the order they are tried on a credit: interest
#: on equity says "JUROS" too, and a fund's income says "RENDIMENTO" too.
_CREDIT_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("jcp", re.compile(r"JUROS S/? ?CAP|JUROS SOBRE CAPITAL|\bJCP\b")),
    ("dividend", re.compile(r"DIVIDEND")),
    ("amortization", re.compile(r"AMORTIZ")),
    ("coupon", re.compile(r"\bCUPO[MN]|\bCOUPON")),
    ("income", re.compile(r"\bRENDIMENTO")),
)
_TAX = re.compile(r"\bIRRF\b|\bIR S/|IMPOSTO DE RENDA")
KINDS = ("dividend", "jcp", "income", "coupon", "amortization", "tax", KIND_DISTRIBUTION)

#: Uppercase fragments a candidate's description has to hold, checked in SQL
#: before the patterns above so a sync reads only the rows that might match.
_SQL_HINTS = ("JUROS", "JCP", "DIVIDEND", "AMORTIZ", "CUPO", "COUPON", "RENDIMENTO", "IRRF", "IR S/", "IMPOSTO")

_TOKEN = re.compile(r"[A-Z0-9]+")
# A ticker on a quote provider can carry its exchange: PETR4.SA.
_EXCHANGE_SUFFIX = re.compile(r"\.[A-Z]{1,4}$")
# An ISIN names a bond, not a ticker a broker writes in a description.
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def _fold(text: Optional[str]) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).upper()


def kind_of(description: Optional[str], tx_type: str) -> Optional[str]:
    """The payout a description names, or None.

    A credit is a payout; a debit is only ever the tax withheld on one.
    """
    text = _fold(description)
    if tx_type == "debit":
        return "tax" if _TAX.search(text) else None
    for kind, pattern in _CREDIT_KINDS:
        if pattern.search(text):
            return kind
    return None


def keys_of(asset: Asset) -> set[str]:
    """The codes a broker writes for the holding: its ticker and, for a bond
    the connection reported, the code it carries (a debenture's VAMO34)."""
    keys: set[str] = set()
    if asset.ticker:
        keys.add(_EXCHANGE_SUFFIX.sub("", asset.ticker.strip().upper()))
    metadata = asset.external_metadata if isinstance(asset.external_metadata, dict) else {}
    code = metadata.get("code")
    if isinstance(code, str) and code.strip():
        code = code.strip().upper()
        if not _ISIN.match(code):
            keys.add(code)
    # A key of one or two characters would match words in any description.
    return {key for key in keys if len(key) >= 4}


def _holding_for(description: str, by_key: dict[str, list[Asset]]) -> Optional[Asset]:
    tokens = set(_TOKEN.findall(_fold(description)))
    found: dict[uuid.UUID, Asset] = {}
    for token in tokens:
        for asset in by_key.get(token, ()):
            found[asset.id] = asset
    if len(found) > 1:
        # Two codes in one description, or one code held twice: a sold
        # position archived next to the one held now goes first.
        active = {aid: asset for aid, asset in found.items() if not asset.is_archived}
        found = active if active else found
    return next(iter(found.values())) if len(found) == 1 else None


def _signed(tx: Transaction, kind: str) -> Decimal:
    amount = abs(Decimal(tx.amount))
    return -amount if kind == "tax" else amount


async def match(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    """Link the workspace's payout rows to their holdings; returns how many
    links were added. Idempotent: a row already linked is refreshed with its
    transaction's amount and date, and a row that no longer names a payout or
    a single holding loses its link."""
    assets = list(
        (await session.execute(select(Asset).where(Asset.workspace_id == workspace_id))).scalars()
    )
    by_key: dict[str, list[Asset]] = {}
    for asset in assets:
        for key in keys_of(asset):
            by_key.setdefault(key, []).append(asset)

    existing = {
        row.transaction_id: row
        for row in (
            await session.execute(
                select(AssetIncome).where(
                    AssetIncome.workspace_id == workspace_id,
                    AssetIncome.source == SOURCE_ACCOUNT,
                )
            )
        ).scalars()
    }
    # A credit the person marked stays as they marked it (ADR 0162).
    marked = set(
        (
            await session.execute(
                select(AssetIncome.transaction_id).where(
                    AssetIncome.workspace_id == workspace_id,
                    AssetIncome.source == SOURCE_MANUAL,
                )
            )
        ).scalars()
    )
    if not by_key and not existing:
        return 0

    upper = func.upper(Transaction.description)
    candidates = (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.transfer_pair_id.is_(None),
                Transaction.source != "opening_balance",
                or_(*(upper.like(f"%{hint}%") for hint in _SQL_HINTS)),
            )
        )
    ).scalars()

    added = 0
    seen: set[uuid.UUID] = set()
    for tx in candidates:
        if tx.id in marked:
            continue
        kind = kind_of(tx.description, tx.type)
        asset = _holding_for(tx.description, by_key) if kind else None
        if kind is None or asset is None:
            continue
        seen.add(tx.id)
        row = existing.get(tx.id)
        if row is None:
            session.add(
                AssetIncome(
                    workspace_id=workspace_id,
                    asset_id=asset.id,
                    transaction_id=tx.id,
                    kind=kind,
                    amount=_signed(tx, kind),
                    currency=tx.currency,
                    date=tx.date,
                    source=SOURCE_ACCOUNT,
                )
            )
            added += 1
            continue
        row.asset_id = asset.id
        row.kind = kind
        row.amount = _signed(tx, kind)
        row.currency = tx.currency
        row.date = tx.date

    for tx_id, row in existing.items():
        if tx_id not in seen:
            await session.delete(row)
    await session.flush()
    return added


class IncomeError(ValueError):
    """A transaction that cannot be marked as money back from an asset."""


async def mark_received(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    asset: Asset,
    transaction_ids: list[uuid.UUID],
) -> int:
    """Mark credits as money the asset paid back, a consortium group's
    distribution when a quota is drawn (ADR 0162). Returns how many were added.

    Each must be a credit of the workspace, not a transfer and not linked to an
    asset as a payment into it (it would count twice). A credit already marked
    for this asset is left as it is; one linked to another holding is refused.
    Nothing is written unless every one can be marked.
    """
    ids = list(dict.fromkeys(transaction_ids))
    if not ids:
        return 0
    rows = {
        tx.id: tx
        for tx in (
            await session.execute(
                select(Transaction).where(
                    Transaction.workspace_id == workspace_id, Transaction.id.in_(ids)
                )
            )
        ).scalars()
    }
    missing = [str(tx_id) for tx_id in ids if tx_id not in rows]
    if missing:
        raise LookupError(f"Transactions not found: {', '.join(missing)}")
    linked = {
        row.transaction_id: row
        for row in (
            await session.execute(select(AssetIncome).where(AssetIncome.transaction_id.in_(ids)))
        ).scalars()
    }
    added = 0
    for tx_id in ids:
        tx = rows[tx_id]
        if tx.type != "credit":
            raise IncomeError(f"Only money that came in can be marked as received: {tx.description}")
        if tx.transfer_pair_id is not None:
            raise IncomeError(f"A transfer between your accounts is not money back: {tx.description}")
        if tx.asset_id is not None:
            raise IncomeError(
                f"Already linked to an asset as a payment into it: {tx.description}"
            )
        row = linked.get(tx_id)
        if row is not None:
            if row.asset_id == asset.id and row.source == SOURCE_MANUAL:
                continue
            raise IncomeError(f"Already counted as a payout of another holding: {tx.description}")
        session.add(
            AssetIncome(
                workspace_id=workspace_id,
                asset_id=asset.id,
                transaction_id=tx.id,
                kind=KIND_DISTRIBUTION,
                amount=abs(Decimal(tx.amount)),
                currency=tx.currency,
                date=tx.date,
                source=SOURCE_MANUAL,
            )
        )
        added += 1
    await session.flush()
    return added


async def unmark_received(
    session: AsyncSession, workspace_id: uuid.UUID, asset: Asset, transaction_id: uuid.UUID
) -> None:
    """Undo `mark_received` for one credit; the transaction is not touched."""
    row = (
        await session.execute(
            select(AssetIncome).where(
                AssetIncome.workspace_id == workspace_id,
                AssetIncome.asset_id == asset.id,
                AssetIncome.transaction_id == transaction_id,
                AssetIncome.source == SOURCE_MANUAL,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise LookupError("This credit is not marked as received from the asset")
    await session.delete(row)
    await session.flush()


async def received(session: AsyncSession, asset: Asset) -> list[AssetIncome]:
    """The credits marked as money back from the asset, oldest first."""
    return list(
        (
            await session.execute(
                select(AssetIncome)
                .where(AssetIncome.asset_id == asset.id, AssetIncome.source == SOURCE_MANUAL)
                .order_by(AssetIncome.date, AssetIncome.id)
            )
        ).scalars()
    )


async def received_read(session: AsyncSession, asset: Asset):
    """`received` as the API and the MCP show it, with the transactions'
    descriptions and the total in the asset's currency."""
    from app.schemas.illiquid_returns import AssetReceivedItem, AssetReceivedRead

    rows = await received(session, asset)
    descriptions = {
        tx_id: description
        for tx_id, description in (
            await session.execute(
                select(Transaction.id, Transaction.description).where(
                    Transaction.id.in_([row.transaction_id for row in rows if row.transaction_id])
                )
            )
        ).all()
    } if rows else {}
    return AssetReceivedRead(
        asset_id=asset.id,
        currency=asset.currency,
        group_quotas=asset.group_quotas,
        held_quotas=asset.held_quotas,
        total=sum(
            (Decimal(row.amount) for row in rows if row.currency.upper() == asset.currency.upper()),
            Decimal("0"),
        ),
        items=[
            AssetReceivedItem(
                transaction_id=row.transaction_id,
                date=row.date,
                description=descriptions.get(row.transaction_id, ""),
                amount=Decimal(row.amount),
                currency=row.currency,
            )
            for row in rows
            if row.transaction_id is not None
        ],
    )


async def candidates(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    *,
    since: date,
    search: Optional[str] = None,
    limit: int = 50,
) -> list[Transaction]:
    """Credits that could be marked as received: money in since ``since``, not
    a transfer, not linked to an asset nor counted as a payout yet."""
    taken = select(AssetIncome.transaction_id).where(
        AssetIncome.workspace_id == workspace_id, AssetIncome.transaction_id.is_not(None)
    )
    query = select(Transaction).where(
        Transaction.workspace_id == workspace_id,
        Transaction.type == "credit",
        Transaction.transfer_pair_id.is_(None),
        Transaction.asset_id.is_(None),
        Transaction.source != "opening_balance",
        Transaction.date >= since,
        Transaction.id.not_in(taken),
    )
    if search:
        query = query.where(
            func.upper(Transaction.description).contains(search.upper(), autoescape=True)
        )
    return list(
        (
            await session.execute(
                query.order_by(Transaction.date.desc(), Transaction.id).limit(limit)
            )
        ).scalars()
    )


async def safe_match(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    """`match` inside a sync: a failure here is logged and rolled back to
    before it, never the sync's."""
    try:
        async with session.begin_nested():
            await match(session, workspace_id)
    except Exception:  # pragma: no cover - logged, the sync goes on
        logger.exception("Could not link payouts to holdings in workspace %s", workspace_id)


@dataclass(frozen=True)
class IncomeRow:
    id: uuid.UUID
    asset_id: uuid.UUID
    transaction_id: Optional[uuid.UUID]
    kind: str
    amount: Decimal
    currency: str
    date: date


async def list_incomes(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    *,
    asset_ids: Optional[list[uuid.UUID]] = None,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> list[IncomeRow]:
    """The workspace's payouts, newest first, optionally of some holdings and
    within dates (both inclusive)."""
    query = select(AssetIncome).where(AssetIncome.workspace_id == workspace_id)
    if asset_ids is not None:
        query = query.where(AssetIncome.asset_id.in_(asset_ids))
    if start is not None:
        query = query.where(AssetIncome.date >= start)
    if end is not None:
        query = query.where(AssetIncome.date <= end)
    rows = (
        await session.execute(query.order_by(AssetIncome.date.desc(), AssetIncome.id))
    ).scalars()
    return [
        IncomeRow(
            id=row.id,
            asset_id=row.asset_id,
            transaction_id=row.transaction_id,
            kind=row.kind,
            amount=Decimal(row.amount),
            currency=row.currency,
            date=row.date,
        )
        for row in rows
    ]


async def by_asset_and_date(
    session: AsyncSession, asset_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[date, list[tuple[Decimal, str]]]]:
    """Each holding's payouts by date, signed, with their currency: what the
    return calculation takes out of the holding on each day."""
    if not asset_ids:
        return {}
    rows = (
        await session.execute(select(AssetIncome).where(AssetIncome.asset_id.in_(asset_ids)))
    ).scalars()
    out: dict[uuid.UUID, dict[date, list[tuple[Decimal, str]]]] = {}
    for row in rows:
        out.setdefault(row.asset_id, {}).setdefault(row.date, []).append(
            (Decimal(row.amount), row.currency)
        )
    return out


async def build_incomes(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    *,
    start: Optional[date] = None,
    end: Optional[date] = None,
    asset_id: Optional[uuid.UUID] = None,
):
    """The payouts in a range (the last 12 months by default), each in its
    own currency and in ``currency``, with each holding's total."""
    from app.core.app_clock import app_today
    from app.schemas.portfolio_analysis import AssetIncomeItem, AssetIncomesRead, AssetIncomeTotal
    from app.services.fx_rate_service import convert_or_none

    end = end or app_today()
    start = start or date(end.year - 1, end.month, 1)
    rows = await list_incomes(
        session,
        workspace_id,
        asset_ids=[asset_id] if asset_id is not None else None,
        start=start,
        end=end,
    )
    names = {
        asset.id: asset
        for asset in (
            await session.execute(
                select(Asset).where(Asset.id.in_({row.asset_id for row in rows}))
            )
        ).scalars()
    } if rows else {}

    items: list[AssetIncomeItem] = []
    totals: dict[uuid.UUID, tuple[Decimal, int]] = {}
    unconverted: set[str] = set()
    for row in rows:
        asset = names.get(row.asset_id)
        if asset is None:
            continue
        value, _rate = await convert_or_none(
            session, row.amount, row.currency, currency, row.date, allow_fetch=False
        )
        if value is None:
            unconverted.add(row.currency)
        else:
            total, count = totals.get(row.asset_id, (Decimal("0"), 0))
            totals[row.asset_id] = (total + value, count + (0 if row.kind == "tax" else 1))
        items.append(
            AssetIncomeItem(
                id=row.id,
                asset_id=row.asset_id,
                asset_name=asset.display_label,
                ticker=asset.ticker,
                transaction_id=row.transaction_id,
                kind=row.kind,
                date=row.date,
                amount=row.amount,
                currency=row.currency,
                amount_primary=value,
            )
        )
    by_asset = sorted(
        (
            AssetIncomeTotal(
                asset_id=aid,
                asset_name=names[aid].name,
                ticker=names[aid].ticker,
                total=total.quantize(Decimal("0.01")),
                count=count,
            )
            for aid, (total, count) in totals.items()
        ),
        key=lambda item: item.total,
        reverse=True,
    )
    return AssetIncomesRead(
        start_date=start,
        end_date=end,
        currency=currency,
        items=items,
        by_asset=by_asset,
        total=sum((item.total for item in by_asset), Decimal("0")),
        unconverted_currencies=sorted(unconverted),
    )
