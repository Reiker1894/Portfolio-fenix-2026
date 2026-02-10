from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from core.models import TradeStatus
from core.services.daily_prices import sync_daily_history_and_get_last
from core.validations import (
    compute_equity_usd,
    compute_portfolio_gross_exposure_usd,
    compute_portfolio_unrealized_pnl_usd,
    compute_realized_pnl_usd,
    validate_portfolio_state,
)
from db.repositories import SettingsRepo, TradesRepo, PortfolioSnapshotsRepo


def utc_today_str() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def upsert_today_snapshot(session: Session, *, unlock_requested: bool) -> None:
    """
    Creates/updates today's (UTC) snapshot.
    Uses daily last close prices (if available) to compute unrealized PnL.
    """
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()

    active = [t for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]
    tickers = [t.ticker for t in active]

    snapshots = {}
    if tickers:
        snapshots = sync_daily_history_and_get_last(session, settings, tickers)

    live_prices = {k: v.last_close for k, v in snapshots.items() if v.last_close is not None}

    realized = compute_realized_pnl_usd(trades)
    unreal = compute_portfolio_unrealized_pnl_usd(active, live_prices)
    equity = compute_equity_usd(settings, realized, unreal)

    gross_exposure = compute_portfolio_gross_exposure_usd(active)
    lev_used = gross_exposure / settings.initial_margin_usd

    port_res = validate_portfolio_state(trades, settings, live_prices=live_prices, unlock_requested=unlock_requested)

    paused = 1 if (any("PAUSED" in x for x in port_res.locks) or bool(port_res.errors)) else 0

    row = {
        "date": utc_today_str(),
        "equity_usd": float(equity),
        "realized_pnl_usd": float(realized),
        "unrealized_pnl_usd": float(unreal),
        "gross_exposure_usd": float(gross_exposure),
        "leverage_used": float(lev_used),
        "market_mode": settings.market_mode.value,
        "unlock_requested": 1 if unlock_requested else 0,
        "paused": paused,
        "warnings": " | ".join(port_res.warnings),
        "errors": " | ".join(port_res.errors),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    PortfolioSnapshotsRepo(session).upsert_snapshot(row)
