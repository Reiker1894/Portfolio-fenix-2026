from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd
import yfinance as yf

from core.models import (
    AssetClass,
    Settings,
    Trade,
    TradeSource,
    TradeStatus,
    TradeTarget,
    TradeType,
)
from db.database import get_session
from db.repositories import (
    SettingsRepo,
    TradesRepo,
    PriceHistoryRepo,
    PortfolioSnapshotsRepo,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_float(x: str) -> float:
    # supports "133,86" -> 133.86
    return float(x.replace(",", ".").strip())


@dataclass(frozen=True)
class SeedTradeSpec:
    ticker: str
    entry: float
    stop: float
    target: float
    be: float
    capital_usd: float


def make_trade_from_spec(spec: SeedTradeSpec) -> Trade:
    t = Trade(
        ticker=spec.ticker,
        asset_class=AssetClass.STOCK,
        source=TradeSource.PROPIO,  # puedes cambiar a DANIEL si quieres
        trade_type=TradeType.LONG,
        entry=spec.entry,
        stop=spec.stop,
        be=spec.be if spec.be and spec.be > 0 else spec.entry,
        capital_assigned_usd=spec.capital_usd,
        entered=True,
        status=TradeStatus.ACTIVE,
        created_at=utc_now(),
        entered_at=utc_now(),
        notes="Seeded demo trade (Entered/ACTIVE).",
    )
    t.targets = [
        TradeTarget(
            trade_id=t.id,
            target_name="TF",
            price=spec.target,
            size_pct=1.0,
        )
    ]
    return t


def download_daily_close(ticker: str, period: str = "6mo") -> pd.Series:
    """
    Returns a Series indexed by date (YYYY-MM-DD) with Close prices.
    Raises if Yahoo fails.
    """
    df = yf.download(
        tickers=ticker,
        period=period,
        interval="1d",
        progress=False,
        auto_adjust=False,
        threads=False,
    )
    if df is None or df.empty:
        raise RuntimeError(f"No data returned for {ticker} (Yahoo/yfinance).")

    close = df["Close"].dropna()
    if close.empty:
        raise RuntimeError(f"No Close data for {ticker} (Yahoo/yfinance).")

    # index is DatetimeIndex -> convert to YYYY-MM-DD
    close.index = close.index.date
    s = close.copy()
    s.index = [d.isoformat() for d in s.index]  # type: ignore
    return s.astype(float)


def upsert_price_history(session, ticker: str, close_series: pd.Series) -> None:
    repo = PriceHistoryRepo(session)
    rows = []
    for d, c in close_series.items():
        rows.append({"date": str(d), "close": float(c), "adj_close": None, "volume": None})
    repo.upsert_daily_bars(ticker, rows)


def build_and_upsert_portfolio_snapshots(
    session,
    settings: Settings,
    trades: List[Trade],
    closes_by_ticker: Dict[str, pd.Series],
) -> int:
    """
    Builds daily portfolio snapshots (UTC date strings) using closes from Yahoo.
    Assumes positions remain open through the whole period (simulated).
    """
    snap_repo = PortfolioSnapshotsRepo(session)

    # Align dates: take intersection of available dates across tickers we have
    date_sets = [set(s.index) for s in closes_by_ticker.values()]
    common_dates = sorted(set.intersection(*date_sets)) if date_sets else []
    if not common_dates:
        return 0

    # Exposure is constant in this simulation (capital assigned)
    gross_exposure = sum(t.capital_assigned_usd for t in trades)
    lev_used = gross_exposure / settings.initial_margin_usd

    inserted = 0

    for d in common_dates:
        unreal = 0.0
        for t in trades:
            px = float(closes_by_ticker[t.ticker].loc[d])
            qty = t.capital_assigned_usd / t.entry
            # LONG PnL
            unreal += (px - t.entry) * qty

        realized = 0.0  # simulated: no closed trades in the past series
        equity = settings.initial_margin_usd + realized + unreal

        row = {
            "date": d,  # YYYY-MM-DD (treated as UTC date for snapshots)
            "equity_usd": float(equity),
            "realized_pnl_usd": float(realized),
            "unrealized_pnl_usd": float(unreal),
            "gross_exposure_usd": float(gross_exposure),
            "leverage_used": float(lev_used),
            "market_mode": settings.market_mode.value,
            "unlock_requested": 0,
            "paused": 0,
            "warnings": "",
            "errors": "",
            "updated_at": utc_now().isoformat(),
        }
        snap_repo.upsert_snapshot(row)
        inserted += 1

    return inserted


def main() -> None:
    # ---- Your provided trades ----
    specs = [
        SeedTradeSpec(
            ticker="XOM",
            entry=to_float("133,86"),
            stop=to_float("117,39"),
            target=to_float("205,16"),
            be=to_float("144,27"),
            capital_usd=200.0,  # ajusta si quieres
        ),
        SeedTradeSpec(
            ticker="VAL",
            entry=to_float("62,74"),
            stop=to_float("46,05"),
            target=to_float("84,17"),
            be=0.0,  # no provided -> defaults to entry
            capital_usd=200.0,  # ajusta si quieres
        ),
    ]

    with get_session() as session:
        # Load or create settings
        srepo = SettingsRepo(session)
        settings = srepo.get()

        trepo = TradesRepo(session)

        # Upsert trades
        trades = []
        for spec in specs:
            t = make_trade_from_spec(spec)
            trepo.upsert_trade(t)
            trades.append(t)

        print(f"✅ Seeded trades: {len(trades)} (Entered/ACTIVE)")

    # ---- Try Yahoo download & seed price history + snapshots ----
    try:
        closes_by_ticker: Dict[str, pd.Series] = {}
        with get_session() as session:
            settings = SettingsRepo(session).get()
            phrepo = PriceHistoryRepo(session)

            for spec in specs:
                print(f"Downloading daily history from Yahoo for {spec.ticker} ...")
                s = download_daily_close(spec.ticker, period="6mo")
                closes_by_ticker[spec.ticker] = s
                upsert_price_history(session, spec.ticker, s)

            # Build portfolio snapshots from Yahoo closes
            inserted = build_and_upsert_portfolio_snapshots(session, settings, trades, closes_by_ticker)
            print(f"✅ Seeded portfolio daily snapshots (UTC dates): {inserted}")

    except Exception as e:
        print("⚠️ Could not seed Yahoo-based history/snapshots.")
        print("Reason:", str(e))
        print("Trades were seeded, but snapshots were NOT created (to avoid inventing prices).")
        print("If Yahoo is rate-limiting (HTTP 429) in Codespaces, run this script locally or on a VPS and push the DB/code.")


if __name__ == "__main__":
    main()

