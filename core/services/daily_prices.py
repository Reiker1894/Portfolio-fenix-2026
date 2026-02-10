from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Optional

import pandas as pd
import yfinance as yf
from sqlalchemy.orm import Session

from core.models import Settings
from db.repositories import PriceHistoryRepo


@dataclass(frozen=True)
class DailyPriceSnapshot:
    ticker: str
    last_date: Optional[str]   # YYYY-MM-DD
    last_close: Optional[float]
    is_stale: bool
    source: str  # "yfinance" | "db" | "none"
    error: Optional[str] = None


def _download_daily_history(ticker: str, years: int) -> pd.DataFrame:
    period = f"{years}y"
    return yf.download(
        tickers=ticker,
        period=period,
        interval="1d",
        progress=False,
        auto_adjust=False,
        threads=False,
    )


def sync_daily_history_and_get_last(
    session: Session,
    settings: Settings,
    tickers: Iterable[str],
) -> Dict[str, DailyPriceSnapshot]:
    repo = PriceHistoryRepo(session)
    out: Dict[str, DailyPriceSnapshot] = {}

    unique = sorted({t.strip().upper() for t in tickers if t and t.strip()})
    if not unique:
        return out

    for t in unique:
        fetched = False
        error: Optional[str] = None

        try:
            if settings.daily_price_refresh:
                if not repo.has_recent_refresh(t, max_age_days=settings.price_refresh_days):
                    df = _download_daily_history(t, settings.history_years)
                    if df is None or df.empty:
                        error = "No daily data returned by Yahoo"
                    else:
                        rows = []
                        for idx, r in df.iterrows():
                            date_str = idx.date().isoformat()
                            close = r.get("Close")
                            if close is None or pd.isna(close):
                                continue

                            rows.append(
                                {
                                    "date": date_str,
                                    "close": float(close),
                                    "adj_close": float(r.get("Adj Close")) if "Adj Close" in df.columns and not pd.isna(r.get("Adj Close")) else None,
                                    "volume": float(r.get("Volume")) if "Volume" in df.columns and not pd.isna(r.get("Volume")) else None,
                                }
                            )
                        repo.upsert_daily_bars(t, rows)
                        fetched = True
        except Exception as e:
            error = str(e)

        last_date, last_close = repo.get_last_close(t)

        if last_close is not None:
            out[t] = DailyPriceSnapshot(
                ticker=t,
                last_date=last_date,
                last_close=last_close,
                is_stale=(error is not None),
                source="yfinance" if fetched else "db",
                error=error,
            )
        else:
            out[t] = DailyPriceSnapshot(
                ticker=t,
                last_date=None,
                last_close=None,
                is_stale=True,
                source="none",
                error=error or "No DB data",
            )

    return out

