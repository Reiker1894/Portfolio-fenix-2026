from __future__ import annotations

from datetime import datetime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, Float, Integer, Text


class Base(DeclarativeBase):
    pass


class TradeTable(Base):
    __tablename__ = "trades"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    ticker: Mapped[str] = mapped_column(String, index=True)

    asset_class: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String)
    trade_type: Mapped[str] = mapped_column(String)

    entry: Mapped[float] = mapped_column(Float)
    stop: Mapped[float] = mapped_column(Float)
    be: Mapped[float] = mapped_column(Float)
    capital_assigned_usd: Mapped[float] = mapped_column(Float)

    entered: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)

    created_at: Mapped[str] = mapped_column(String)
    entered_at: Mapped[str | None] = mapped_column(String, nullable=True)
    closed_at: Mapped[str | None] = mapped_column(String, nullable=True)

    notes: Mapped[str] = mapped_column(Text, default="")

    close_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_pnl_usd: Mapped[float | None] = mapped_column(Float, nullable=True)


class TradeTargetTable(Base):
    __tablename__ = "trade_targets"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    trade_id: Mapped[str] = mapped_column(String, index=True)

    target_name: Mapped[str] = mapped_column(String)
    price: Mapped[float] = mapped_column(Float)
    size_pct: Mapped[float] = mapped_column(Float)

    hit: Mapped[int] = mapped_column(Integer, default=0)
    hit_at: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")


class SettingsTable(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value_json: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(String)


class PriceCacheTable(Base):
    __tablename__ = "price_cache"

    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    last_price: Mapped[float] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String, default="yfinance")
    is_stale: Mapped[int] = mapped_column(Integer, default=0)


class PlanEventTable(Base):
    __tablename__ = "events_withdrawals"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    event_type: Mapped[str] = mapped_column(String)
    amount_usd: Mapped[float] = mapped_column(Float, default=0.0)
    milestone_value_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    notes: Mapped[str] = mapped_column(Text, default="")

class PriceHistoryDailyTable(Base):
    __tablename__ = "price_history_daily"

    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[str] = mapped_column(String, primary_key=True)  # YYYY-MM-DD

    close: Mapped[float] = mapped_column(Float)
    adj_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)

    updated_at: Mapped[str] = mapped_column(String)

class PortfolioDailySnapshotTable(Base):
    __tablename__ = "portfolio_daily_snapshots"

    date: Mapped[str] = mapped_column(String, primary_key=True)  # UTC date: YYYY-MM-DD

    equity_usd: Mapped[float] = mapped_column(Float)
    realized_pnl_usd: Mapped[float] = mapped_column(Float)
    unrealized_pnl_usd: Mapped[float] = mapped_column(Float)

    gross_exposure_usd: Mapped[float] = mapped_column(Float)
    leverage_used: Mapped[float] = mapped_column(Float)

    market_mode: Mapped[str] = mapped_column(String)
    unlock_requested: Mapped[int] = mapped_column(Integer, default=0)

    paused: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[str] = mapped_column(Text, default="")
    errors: Mapped[str] = mapped_column(Text, default="")

    updated_at: Mapped[str] = mapped_column(String)

