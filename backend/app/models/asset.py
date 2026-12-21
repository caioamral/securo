import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, false, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.asset_group import AssetGroup
    from app.models.asset_transaction import AssetTransaction
    from app.models.asset_value import AssetValue



# Asset types a loan can be secured against (a mortgage, a car financing, the
# bank loan that pays the keys of a property bought under construction).
LOAN_COLLATERAL_TYPES = frozenset({"real_estate", "pre_construction", "vehicle"})

# Decimal precision of the asset price fields (last_price, average_price,
# Numeric(18,6)). FX conversions of asset values keep this many decimals so a
# sub-cent market price survives the conversion instead of rounding to 0.00
# (issue #622). Monetary amounts keep two.
ASSET_PRICE_DECIMALS = 6
ASSET_QUANTITY_DECIMALS = 8

# external_metadata key for the date a sync provider says its reported value
# is as of. The sync writes a fresh AssetValue every day, so a balance the
# provider stopped moving still looks current; this date is what exposes it.
PROVIDER_VALUE_DATE_METADATA_KEY = "_securo_provider_value_date"
# Marks a sale date the sync set (a provider withdrawal, or a holding it archived).
PROVIDER_SELL_DATE_METADATA_KEY = "_securo_provider_sell_date"

# external_metadata key for the value the provider last reported for a synced
# holding. A holding priced from a linked ticker shows units x quote instead,
# so unlinking the ticker restores today's point from this figure.
PROVIDER_VALUE_METADATA_KEY = "_securo_provider_value"
# Asset.external_id prefix of a reserve synced as an asset (ADR 0210).
RESERVE_ASSET_EXTERNAL_ID_PREFIX = "reserved:"
# external_metadata key set on a reserve asset the sync archived (the reserve
# went away, the switch was turned off, or its connection was deleted or
# unlinked), so the sync may bring it back (ADR 0210). An archive or restore
# by the user clears it, so the sync never undoes the user's choice.
RESERVE_ARCHIVED_BY_SYNC_METADATA_KEY = "archived_by_sync"
# external_metadata key holding the sale date switch-off took off a reserve
# asset whose reserve had left: off, the reserve does not count; back on,
# the date returns and the past is as it was (ADR 0210). An archive or
# restore by the user drops it.
RESERVE_KEPT_SALE_DATE_METADATA_KEY = "reserve_kept_sale_date"
# external_metadata key holding the first day a complete list left a reserve
# out, cleared when one reports it again. Whether a reserve is there is kept
# apart from who archived its asset, so the sync records each absence once
# (ADR 0210).
RESERVE_MISSING_SINCE_METADATA_KEY = "reserve_missing_since"


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        Index(
            "ux_assets_workspace_source_external",
            "workspace_id",
            "source",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
            sqlite_where=text("external_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    # real_estate, pre_construction, consortium, vehicle, valuable, investment, other
    type: Mapped[str] = mapped_column(String(50))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    # Broker files without a currency column used agorot for holdings migrated from ILA.
    legacy_agorot_imports: Mapped[bool] = mapped_column(Boolean, server_default=false())
    units: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=17, scale=ASSET_QUANTITY_DECIMALS), nullable=True)
    # manual, growth_rule, market_price, contributions (ADR 0090: the value is
    # what was paid in, purchase_price plus the transactions linked to it)
    valuation_method: Mapped[str] = mapped_column(String(20), default="manual")
    purchase_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    purchase_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    sell_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    sell_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    growth_type: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # percentage, absolute
    growth_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=6), nullable=True)
    growth_frequency: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # daily, weekly, monthly, yearly
    growth_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    purchase_price_primary: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)

    # Provider-agnostic sync fields. `source` tags where the asset came from
    # ("manual", "pluggy", ...). `external_id` is the source's stable ID for
    # the same logical holding across syncs. `connection_id` links back to the
    # provider connection when the source requires authentication.
    connection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_connections.id", ondelete="SET NULL"), nullable=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(128), default="manual")
    isin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    maturity_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    external_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Optional parent group ("wallet"). NULL means ungrouped. Deleting a
    # group nullifies this field rather than removing the asset.
    group_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset_groups.id", ondelete="SET NULL"), nullable=True
    )

    # Market-priced assets (valuation_method="market_price"). `ticker` is the
    # Yahoo Finance symbol (AAPL, BTC-USD, PETR4.SA). `last_price` is the
    # most recent quote cached on the row so list views don't re-hit yfinance.
    ticker: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ticker_exchange: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    last_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=18, scale=6), nullable=True
    )
    last_price_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Weighted-average cost per unit (preço médio), derived from the
    # asset_transactions ledger and cached here for cheap list reads. For
    # ledger-backed holdings `purchase_price` caches the total cost basis of
    # the currently-held units, so `gain_loss = current_value - purchase_price`
    # stays meaningful as the unrealized gain (issue #235).
    average_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=18, scale=6), nullable=True
    )
    # Cumulative realized gain/loss from sell transactions, in asset currency.
    realized_gain: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=18, scale=2), nullable=True
    )
    # Fully-formed logo URL — populated at create time for market-priced
    # assets when a logo provider is configured. Null means "no logo, use
    # the type icon". Frontend swaps to the type icon on <img> load error.
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # What the transactions linked to this asset paid in, less what came back
    # from it, in the asset's currency (ADR 0090). A cache of the links, kept
    # by `asset_contribution_service.refresh`; null while nothing is linked.
    contributed_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=15, scale=2), nullable=True
    )
    # What the contract commits to in all, in the asset's currency: a
    # consortium's letter, a property's price, a fund's committed capital
    # (ADR 0091). Optional; shown against what was paid and what is left.
    committed_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=15, scale=2), nullable=True
    )
    # How many quotas a consortium group has in all (24 in a group of 24),
    # whether the person holds one or a share of them (ADR 0162). Each
    # contemplation pays a distribution back; the card counts them against it.
    group_quotas: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # How much of one quota the person answers for (0.5 is half a quota).
    held_quotas: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    # What the holding is, when the person says so (ADR 0132). Null means
    # derived by `asset_classification` from the provider's report, the type
    # and the name. `asset_class` is one of ASSET_CLASSES; `indexer` one of
    # cdi, selic, ipca, igpm, pre; `indexer_pct` the % of the indexer ("110%
    # do CDI" is 110) and `fixed_rate` the fixed rate or spread a year ("IPCA
    # + 6%" is 6, "pré 12%" is 12).
    asset_class: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    indexer: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    indexer_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=9, scale=4), nullable=True)
    fixed_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=9, scale=4), nullable=True)

    values: Mapped[list["AssetValue"]] = relationship(back_populates="asset", cascade="all, delete-orphan")
    transactions: Mapped[list["AssetTransaction"]] = relationship(
        back_populates="asset", cascade="all, delete-orphan"
    )
    group: Mapped[Optional["AssetGroup"]] = relationship(back_populates="assets")
