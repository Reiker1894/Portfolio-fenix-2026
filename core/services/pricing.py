from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Iterable, Optional, Tuple

import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import Settings
from db.schema import PriceCacheTable


@dataclass(frozen=True)
class PriceSnapshot:
    ticker: str
    price: Optional[float]
    updated_at: Optional[datetime]
    is_stale: bool
    source: str  # "yfinance" | "cache" | "none"
    error: Optional[str] = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


def _is_fresh(updated_at: Optional[datetime], refresh_minutes: int) -> bool:
    if updated_at is None:
        return False
    return (_utc_now() - updated_at) <= timedelta(minutes=refresh_minutes)


def _default_fetcher_yfinance(tickers: list[str]) -> Dict[str, float]:
    """
    Robust batch fetch with fallbacks:
      1) yf.download (batch) intraday 1m
      2) per-ticker fast_info (if available)
      3) per-ticker history fallback
    Returns dict[ticker] -> last_price for tickers that succeeded.
    """
    if not tickers:
        return {}

    tickers = [t.strip().upper() for t in tickers if t and t.strip()]
    prices: Dict[str, float] = {}

    # --- Attempt 1: batch download ---
    try:
        tickers_str = " ".join(tickers)
        df = yf.download(
            tickers=tickers_str,
            period="1d",
            interval="1m",
            progress=False,
            group_by="ticker",
            auto_adjust=False,
            threads=True,
        )

        if df is not None and not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                for t in tickers:
                    if t in prices:
                        continue
                    try:
                        sub = df[t]
                        last_close = float(sub["Close"].dropna().iloc[-1])
                        if last_close > 0:
                            prices[t] = last_close
                    except Exception:
                        continue
            else:
                # single ticker case
                t = tickers[0]
                try:
                    last_close = float(df["Close"].dropna().iloc[-1])
                    if last_close > 0:
                        prices[t] = last_close
                except Exception:
                    pass
    except Exception:
        # swallow; we'll fallback below
        pass

    # --- Attempt 2: fast_info per ticker ---
    missing = [t for t in tickers if t not in prices]
    for t in missing:
        try:
            tk = yf.Ticker(t)
            fi = getattr(tk, "fast_info", None)
            if fi:
                # yfinance fast_info keys vary by version; try common ones
                for key in ("last_price", "lastPrice", "regularMarketPrice"):
                    if key in fi and fi[key] is not None:
                        p = float(fi[key])
                        if p > 0:
                            prices[t] = p
                            break
        except Exception:
            continue

    # --- Attempt 3: history per ticker fallback ---
    missing = [t for t in tickers if t not in prices]
    for t in missing:
        try:
            tk = yf.Ticker(t)
            h = tk.history(period="2d", interval="1h")
            if h is not None and not h.empty:
                last_close = float(h["Close"].dropna().iloc[-1])
                if last_close > 0:
                    prices[t] = last_close
        except Exception:
            continue

    return prices




def get_live_prices(
    session: Session,
    settings: Settings,
    tickers: Iterable[str],
    *,
    fetcher: Optional[Callable[[list[str]], Dict[str, float]]] = None,
) -> Dict[str, PriceSnapshot]:
    """
    Main entrypoint:
      - reads cache
      - fetches stale/missing from yfinance (batch)
      - writes cache
      - returns snapshots per ticker (with stale flag if needed)
    """
    fetcher = fetcher or _default_fetcher_yfinance
    unique = sorted({t.strip().upper() for t in tickers if t and t.strip()})
    out: Dict[str, PriceSnapshot] = {}

    if not unique:
        return out

    # 1) Load cache
    rows = session.execute(
        select(PriceCacheTable).where(PriceCacheTable.ticker.in_(unique))
    ).scalars().all()

    cache: Dict[str, Tuple[Optional[float], Optional[datetime]]] = {}
    for r in rows:
        cache[r.ticker] = (r.last_price, _parse_dt(r.updated_at))

    # 2) Determine which tickers need refresh
    to_fetch: list[str] = []
    refresh_minutes = settings.price_refresh_minutes

    for t in unique:
        price, updated_at = cache.get(t, (None, None))
        if price is None or not _is_fresh(updated_at, refresh_minutes):
            to_fetch.append(t)

    # 3) Fetch new prices (best effort)
    fetched: Dict[str, float] = {}
    fetch_error: Optional[str] = None
    if to_fetch:
        try:
            fetched = fetcher(to_fetch)
        except Exception as e:
            fetch_error = str(e)
            fetched = {}

    now_iso = _utc_now().isoformat()

    # 4) Update cache for fetched
    for t, p in fetched.items():
        # upsert
        row = PriceCacheTable(
            ticker=t,
            last_price=float(p),
            currency=None,
            updated_at=now_iso,
            source="yfinance",
            is_stale=0,
        )
        session.merge(row)

    if fetched:
        session.commit()

    # 5) Build snapshots with fallback to cache if yfinance failed/missing
    for t in unique:
        if t in fetched:
            out[t] = PriceSnapshot(
                ticker=t,
                price=float(fetched[t]),
                updated_at=_utc_now(),
                is_stale=False,
                source="yfinance",
                error=None,
            )
            continue

        cached_price, cached_dt = cache.get(t, (None, None))
        if cached_price is not None:
            # stale if we wanted fetch but didn't get it
            stale = (t in to_fetch)
            out[t] = PriceSnapshot(
                ticker=t,
                price=float(cached_price),
                updated_at=cached_dt,
                is_stale=stale,
                source="cache",
                error=fetch_error if stale else None,
            )
        else:
            out[t] = PriceSnapshot(
                ticker=t,
                price=None,
                updated_at=None,
                is_stale=True,
                source="none",
                error=fetch_error or "No cached price available",
            )

    return out

