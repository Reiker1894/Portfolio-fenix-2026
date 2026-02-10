from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st
import pandas as pd
import requests

from core.models import TradeStatus
from core.services.daily_prices import sync_daily_history_and_get_last
from core.services.portfolio_snapshots import upsert_today_snapshot
from db.database import get_session
from db.repositories import SettingsRepo, TradesRepo, PriceHistoryRepo, PortfolioSnapshotsRepo

st.set_page_config(page_title="Data Sync (Yahoo)", layout="wide")
st.title("Data Sync (Yahoo Finance)")

def yahoo_http_status() -> int | None:
    try:
        r = requests.get(
            "https://query1.finance.yahoo.com/v7/finance/quote?symbols=AAPL",
            timeout=6,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        return r.status_code
    except Exception:
        return None

with get_session() as session:
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()

active = [t for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]
tickers = sorted({t.ticker for t in active})

st.subheader("Yahoo Connectivity Check")
code = yahoo_http_status()
if code is None:
    st.error("Could not reach Yahoo endpoint (network/DNS).")
elif code == 200:
    st.success("Yahoo endpoint OK (HTTP 200).")
elif code == 429:
    st.error("Yahoo is rate-limiting this environment (HTTP 429). yfinance will likely fail.")
else:
    st.warning(f"Yahoo returned HTTP {code}. yfinance may fail.")

st.divider()
st.subheader("Active tickers")
st.write(tickers if tickers else "No active tickers.")

col1, col2 = st.columns(2)

with col1:
    if st.button("Sync daily history now (Yahoo)"):
        if not tickers:
            st.info("No active tickers to sync.")
        else:
            with get_session() as session:
                settings = SettingsRepo(session).get()
                try:
                    snaps = sync_daily_history_and_get_last(session, settings, tickers)
                    st.success("Sync attempted. See results below.")
                    st.session_state["last_sync_snaps"] = {k: v.__dict__ for k, v in snaps.items()}
                except Exception as e:
                    st.error(f"Sync failed: {e}")

with col2:
    if st.button("Upsert today's portfolio snapshot (UTC)"):
        with get_session() as session:
            upsert_today_snapshot(session, unlock_requested=st.session_state.get("unlock_requested", False))
        st.success("Today's snapshot upserted.")
        st.rerun()

st.divider()
st.subheader("Latest available daily closes (from DB)")

if not tickers:
    st.info("No active tickers.")
else:
    with get_session() as session:
        repo = PriceHistoryRepo(session)
        rows = []
        for t in tickers:
            last_date, last_close = repo.get_last_close(t)
            rows.append({"ticker": t, "last_date": last_date, "last_close": last_close})
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True, hide_index=True)

st.divider()
st.subheader("Portfolio snapshots (UTC)")

with get_session() as session:
    snaps = PortfolioSnapshotsRepo(session).list_snapshots()

if not snaps:
    st.info("No snapshots yet.")
else:
    df = pd.DataFrame(
        [{"date": s.date, "equity_usd": s.equity_usd, "unrealized_pnl_usd": s.unrealized_pnl_usd, "updated_at": s.updated_at}
         for s in snaps]
    ).sort_values("date", ascending=False)
    st.dataframe(df, use_container_width=True, hide_index=True)

