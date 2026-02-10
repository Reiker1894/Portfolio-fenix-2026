from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st
import plotly.graph_objects as go

from app.ui.components import badge
from core.calculations import calc_quantity, calc_unrealized_pnl
from core.models import TradeStatus
from core.services.daily_prices import sync_daily_history_and_get_last
from core.services.portfolio_snapshots import upsert_today_snapshot
from core.validations import (
    validate_portfolio_state,
    compute_portfolio_gross_exposure_usd,
    compute_realized_pnl_usd,
    compute_portfolio_unrealized_pnl_usd,
    compute_equity_usd,
)
from db.database import get_session
from db.repositories import SettingsRepo, TradesRepo, PortfolioSnapshotsRepo

st.set_page_config(page_title="Portfolio Overview", layout="wide")
st.title("Portfolio Overview")

# -------------------------
# Load persisted state
# -------------------------
with get_session() as session:
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()

active = [t for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]

# -------------------------
# Daily prices (EOD last close)
# -------------------------
tickers = [t.ticker for t in active]
snapshots = {}
if tickers:
    with get_session() as session:
        snapshots = sync_daily_history_and_get_last(session, settings, tickers)

live_prices = {k: v.last_close for k, v in snapshots.items() if v.last_close is not None}

# -------------------------
# Portfolio metrics
# -------------------------
realized = compute_realized_pnl_usd(trades)
unreal = compute_portfolio_unrealized_pnl_usd(active, live_prices)
equity = compute_equity_usd(settings, realized, unreal)

exposure = compute_portfolio_gross_exposure_usd(active)
lev_used = exposure / settings.initial_margin_usd

unlock_requested = st.session_state.get("unlock_requested", False)
port_res = validate_portfolio_state(trades, settings, live_prices=live_prices, unlock_requested=unlock_requested)

unlock_allowed = "LOCK_UNLOCK_LEVERAGE_CONDITION_NOT_MET" not in port_res.locks
allowed_lev = settings.max_leverage_available if (unlock_requested and unlock_allowed) else settings.max_leverage_allowed
remaining_lev = max(0.0, allowed_lev - lev_used)

max_notional = allowed_lev * settings.initial_margin_usd
remaining_notional = max(0.0, max_notional - exposure)

# -------------------------
# Save today's snapshot (UTC) and load snapshots series
# -------------------------
with get_session() as session:
    upsert_today_snapshot(session, unlock_requested=unlock_requested)
    snap_rows = PortfolioSnapshotsRepo(session).list_snapshots()

# -------------------------
# Header KPIs + status
# -------------------------
c1, c2, c3, c4, c5 = st.columns([1.2, 1.2, 1.2, 1.2, 1.2])

with c1:
    st.metric("Equity (USD)", f"{equity:,.2f}", delta=f"{(equity - settings.initial_margin_usd):,.2f}")

with c2:
    st.metric("Unrealized PnL (USD)", f"{unreal:,.2f}")

with c3:
    st.metric("Realized PnL (USD)", f"{realized:,.2f}")

with c4:
    total_ret_pct = (equity / settings.initial_margin_usd - 1.0) * 100.0
    st.metric("Total Return (%)", f"{total_ret_pct:.2f}%")

with c5:
    if any("PAUSED" in x for x in port_res.locks) or port_res.errors:
        badge("PAUSED / BLOCKED", "red")
    elif port_res.warnings:
        badge("WARNING", "yellow")
    else:
        badge("OK", "green")

st.caption(
    f"Leverage used: {lev_used:.2f}x | Allowed: {allowed_lev:.2f}x | Remaining: {remaining_lev:.2f}x | "
    f"Remaining notional: ${remaining_notional:,.0f}"
)

if port_res.errors:
    st.error(" | ".join(port_res.errors))
if port_res.warnings:
    st.warning(" | ".join(port_res.warnings))

st.divider()

# -------------------------
# Exposure Breakdown (Pie charts)
# -------------------------
st.subheader("Exposure Breakdown")

if not active:
    st.info("No active positions to analyze.")
else:
    df_active = pd.DataFrame(
        [
            {
                "ticker": t.ticker,
                "asset_class": t.asset_class.value,
                "source": t.source.value,
                "trade_type": t.trade_type.value,
                "capital_usd": float(t.capital_assigned_usd),
            }
            for t in active
        ]
    )

    colA, colB, colC = st.columns(3)

    def pie_chart(title: str, labels, values):
        fig = go.Figure(
            data=[go.Pie(labels=labels, values=values, hole=0.35)]
        )
        fig.update_layout(
            title=title,
            margin=dict(l=10, r=10, t=40, b=10),
            legend=dict(orientation="h", y=-0.1),
        )
        return fig

    with colA:
        grp = df_active.groupby("asset_class")["capital_usd"].sum().reset_index()
        st.plotly_chart(pie_chart("By Asset Class", grp["asset_class"], grp["capital_usd"]), use_container_width=True)

    with colB:
        grp = df_active.groupby("source")["capital_usd"].sum().reset_index()
        st.plotly_chart(pie_chart("By Source", grp["source"], grp["capital_usd"]), use_container_width=True)

    with colC:
        grp = df_active.groupby("trade_type")["capital_usd"].sum().reset_index()
        st.plotly_chart(pie_chart("By Trade Type", grp["trade_type"], grp["capital_usd"]), use_container_width=True)

st.divider()

# -------------------------
# Active Positions table (Floating PnL)
# -------------------------
st.subheader("Active Positions (Floating PnL)")

rows = []
for t in active:
    snap = snapshots.get(t.ticker)
    last_close = snap.last_close if snap else None
    last_date = snap.last_date if snap else None
    stale = bool(snap.is_stale) if snap else True

    qty = calc_quantity(t.capital_assigned_usd, t.entry)

    pnl = None
    pnl_pct = None
    if last_close is not None:
        pnl = calc_unrealized_pnl(t.trade_type, t.entry, last_close, qty)
        pnl_pct = (pnl / t.capital_assigned_usd) * 100.0 if t.capital_assigned_usd else None

    rows.append(
        {
            "ticker": t.ticker,
            "type": t.trade_type.value,
            "status": t.status.value,
            "entry": t.entry,
            "last_close": last_close,
            "last_date": last_date,
            "stale": stale,
            "qty": qty,
            "capital_usd": t.capital_assigned_usd,
            "unreal_pnl_usd": pnl,
            "unreal_pnl_pct": pnl_pct,
        }
    )

df_pos = pd.DataFrame(rows)

if df_pos.empty:
    st.info("No active positions.")
else:
    st.dataframe(df_pos, use_container_width=True, hide_index=True)

st.divider()

# -------------------------
# Equity Curve + Returns (Daily Snapshots - UTC)
# -------------------------
st.subheader("Equity Curve (Daily Snapshots - UTC)")

if not snap_rows:
    st.info("No snapshots yet.")
else:
    df_snap = pd.DataFrame(
        [
            {
                "date": r.date,
                "equity_usd": float(r.equity_usd),
                "realized_pnl_usd": float(r.realized_pnl_usd),
                "unrealized_pnl_usd": float(r.unrealized_pnl_usd),
            }
            for r in snap_rows
        ]
    ).sort_values("date")

    st.line_chart(df_snap.set_index("date")["equity_usd"])

    # Daily return
    df_snap["daily_return"] = df_snap["equity_usd"].pct_change()

    st.subheader("Returns (based on available snapshots)")

    def ret_over_days(days: int):
        if len(df_snap) < 2:
            return None
        last = float(df_snap["equity_usd"].iloc[-1])
        df_dt = df_snap.copy()
        df_dt["dt"] = pd.to_datetime(df_dt["date"])
        cutoff = df_dt["dt"].iloc[-1] - pd.Timedelta(days=days)
        past = df_dt[df_dt["dt"] <= cutoff]
        if past.empty:
            return None
        base = float(past["equity_usd"].iloc[-1])
        if base == 0:
            return None
        return (last / base) - 1.0

    last_daily = df_snap["daily_return"].iloc[-1]
    r1m = ret_over_days(30)
    r3m = ret_over_days(90)
    r6m = ret_over_days(180)
    r1y = ret_over_days(365)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Daily", "-" if pd.isna(last_daily) else f"{last_daily*100:.2f}%")
    c2.metric("~1M", "-" if r1m is None else f"{r1m*100:.2f}%")
    c3.metric("~3M", "-" if r3m is None else f"{r3m*100:.2f}%")
    c4.metric("~6M", "-" if r6m is None else f"{r6m*100:.2f}%")
    c5.metric("~1Y", "-" if r1y is None else f"{r1y*100:.2f}%")

    st.caption(
        "Returns are best-effort using the nearest snapshot at/older than each lookback window (UTC). "
        "As your daily snapshot history grows, these become more accurate."
    )

    st.divider()
    st.subheader("Drawdown (based on snapshots)")

    # Compute drawdown series
    df_snap["equity_peak"] = df_snap["equity_usd"].cummax()
    df_snap["drawdown"] = (df_snap["equity_usd"] / df_snap["equity_peak"]) - 1.0

    max_dd = float(df_snap["drawdown"].min())  # negative number
    cur_dd = float(df_snap["drawdown"].iloc[-1])

    d1, d2, d3 = st.columns(3)
    d1.metric("Max Drawdown", f"{max_dd*100:.2f}%")
    d2.metric("Current Drawdown", f"{cur_dd*100:.2f}%")

    # Optional: simple realized risk stats if enough points
    # Daily returns from equity curve (mark-to-market snapshots)
    ret = df_snap["equity_usd"].pct_change().dropna()
    if len(ret) >= 5:
        vol_daily = float(ret.std())
        vol_annual = vol_daily * (252 ** 0.5)
        # Sharpe with rf=0 for MVP
        sharpe = (float(ret.mean()) / vol_daily) * (252 ** 0.5) if vol_daily > 0 else None
        d3.metric("Vol (ann.)", f"{vol_annual*100:.2f}%")
        if sharpe is not None:
            st.caption(f"Sharpe (rf=0, annualized): {sharpe:.2f}")
    else:
        d3.metric("Vol (ann.)", "-")

    # Drawdown chart
    st.line_chart(df_snap.set_index("date")["drawdown"])
    st.caption("Drawdown is computed as equity / rolling peak - 1.0 (UTC daily snapshots).")
