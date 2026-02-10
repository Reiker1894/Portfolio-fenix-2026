from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, ConfigDict, field_validator


# -------------------------
# Enums (strict, auditable)
# -------------------------
class AssetClass(str, Enum):
    STOCK = "STOCK"
    ETF = "ETF"
    CRYPTO = "CRYPTO"


class TradeSource(str, Enum):
    DANIEL = "DANIEL"
    PROPIO = "PROPIO"


class TradeType(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class TradeStatus(str, Enum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    BE = "BE"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class MarketMode(str, Enum):
    TREND = "TREND"
    RANGE = "RANGE"
    HIGH_VOL = "HIGH_VOL"


class EventType(str, Enum):
    MILESTONE = "MILESTONE"
    WITHDRAWAL = "WITHDRAWAL"
    NOTE = "NOTE"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# -------------------------
# Settings (persisted)
# -------------------------
class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Capital plan
    initial_margin_usd: float = 1000.0

    # Leverage
    max_leverage_available: float = 20.0  # theoretical max
    max_leverage_allowed: float = 10.0    # operational cap until unlock
    unlock_equity_gain_pct: float = 0.50  # +50% equity vs initial margin unlocks extra leverage

    # Risk rules
    risk_per_trade_pct: float = 0.20
    max_plan_drawdown_pct: float = 0.50

    # Market state
    market_mode: MarketMode = MarketMode.TREND

    # Milestones
    milestone_values_usd: List[float] = Field(default_factory=lambda: [8000.0, 80000.0])

    # Pricing
    daily_price_refresh: bool = True
    price_refresh_days: int = 1  # refresh max once per N days (default 1 = daily)
    history_years: int = 5       # store last N years of daily data

    # Daniel rules
    allow_trailing_for_daniel: bool = False

    # Crypto exposure rules (based on initial margin)
    crypto_max_pct_of_margin: float = 0.20
    crypto_swing_reserved_pct_of_margin: float = 0.10

    @field_validator("initial_margin_usd")
    @classmethod
    def _margin_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("initial_margin_usd must be > 0")
        return v

    @field_validator("max_leverage_available", "max_leverage_allowed")
    @classmethod
    def _leverage_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("leverage values must be > 0")
        return v

    @field_validator("risk_per_trade_pct", "max_plan_drawdown_pct", "unlock_equity_gain_pct",
                     "crypto_max_pct_of_margin", "crypto_swing_reserved_pct_of_margin")
    @classmethod
    def _pct_range(cls, v: float) -> float:
        if not (0 < v <= 1.0):
            raise ValueError("percentage values must be in (0, 1]")
        return v
    
    @field_validator("price_refresh_days")
    @classmethod
    def _refresh_days(cls, v: int) -> int:
        if v < 1 or v > 30:
            raise ValueError("price_refresh_days must be between 1 and 30")
        return v
    
    @field_validator("history_years")
    @classmethod
    def _history_years(cls, v: int) -> int:
         if v < 1 or v > 20:
            raise ValueError("history_years must be between 1 and 20")
         return v



# -------------------------
# Trade targets (multi-target)
# -------------------------
class TradeTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: str(uuid4()))
    trade_id: str
    target_name: str  # e.g. "T1", "T2", "TF"
    price: float
    size_pct: float = 1.0  # 1.0 means 100% (single target)
    hit: bool = False
    hit_at: Optional[datetime] = None
    notes: str = ""

    @field_validator("price")
    @classmethod
    def _price_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("target price must be > 0")
        return v

    @field_validator("size_pct")
    @classmethod
    def _size_pct_range(cls, v: float) -> float:
        if not (0 < v <= 1.0):
            raise ValueError("size_pct must be in (0, 1]")
        return v


# -------------------------
# Trade (core entity)
# -------------------------
class Trade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: str(uuid4()))
    ticker: str

    asset_class: AssetClass
    source: TradeSource
    trade_type: TradeType

    entry: float
    stop: float
    be: float
    capital_assigned_usd: float

    entered: bool = False
    status: TradeStatus = TradeStatus.PLANNED

    created_at: datetime = Field(default_factory=utc_now)
    entered_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    notes: str = ""

    # For close bookkeeping (MVP)
    close_price: Optional[float] = None
    realized_pnl_usd: Optional[float] = None

    # Targets are stored separately in DB, but we can hydrate for UI
    targets: List[TradeTarget] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _ticker_clean(cls, v: str) -> str:
        v = v.strip().upper()
        if not v:
            raise ValueError("ticker must not be empty")
        return v

    @field_validator("entry", "stop", "be", "capital_assigned_usd")
    @classmethod
    def _positive_numbers(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("numeric fields must be > 0")
        return v


# -------------------------
# Events (milestones/withdrawals)
# -------------------------
class PlanEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: EventType
    amount_usd: float = 0.0
    milestone_value_usd: Optional[float] = None
    created_at: datetime = Field(default_factory=utc_now)
    notes: str = ""

