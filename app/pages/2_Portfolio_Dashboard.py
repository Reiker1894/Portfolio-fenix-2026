from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st
from core.config import APP_NAME, DEFAULT_LAYOUT, DEFAULT_PAGE_TITLE



from datetime import datetime, timezone
from typing import List

import pandas as pd
import streamlit as st

from app.ui.components import badge, dataframe_download_button
from core.calculations import calc_live_metrics, calc_trade_metrics

from core.models import AssetClass, Trade, TradeSource, TradeStatus, TradeType, TradeTarget
from core.validations import validate_portfolio_state, validate_trade_setup
from core.services.daily_prices import sync_daily_history_and_get_last
from db.database import get_session
from db.repositories import SettingsRepo, TradesRepo

st.set_page_config(page_title="Portfolio - Dashboard", layout="wide")
st.title("Portfolio Dashboard")

# ---------- load persisted state ----------
with get_session() as session:
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()

# ---------- price sync (daily history) ----------
tickers = [t.ticker for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]
snapshots = {}
if tickers:
    with get_session() as session:
        snapshots = sync_daily_history_and_get_last(session, settings, tickers)

live_prices = {k: v.last_close for k, v in snapshots.items() if v.last_close is not None}

# ---------- portfolio validation (global locks) ----------
unlock_requested = st.session_state.get("unlock_requested", False)
port_res = validate_portfolio_state(trades, settings, live_prices=live_prices, unlock_requested=unlock_requested)

# ---------- header status ----------
colA, colB, colC, colD = st.columns([1.2, 1.2, 1.2, 2.0])

with colA:
    st.metric("Initial margin (USD)", f"{settings.initial_margin_usd:,.2f}")

with colB:
    # compute equity for display
    from core.validations import compute_realized_pnl_usd, compute_portfolio_unrealized_pnl_usd, compute_equity_usd

    active = [t for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]
    realized = compute_realized_pnl_usd(trades)
    unreal = compute_portfolio_unrealized_pnl_usd(active, live_prices)
    equity = compute_equity_usd(settings, realized, unreal)
    st.metric("Equity (USD)", f"{equity:,.2f}", delta=f"{(equity - settings.initial_margin_usd):,.2f}")

with colC:
    from core.validations import compute_portfolio_gross_exposure_usd

    exposure = compute_portfolio_gross_exposure_usd(trades)
    lev_used = exposure / settings.initial_margin_usd
    st.metric("Leverage used (x)", f"{lev_used:.2f}")

with colD:
    if any("PAUSED" in x for x in port_res.locks) or port_res.errors:
        badge("PAUSED / BLOCKED", "red")
    elif port_res.warnings:
        badge("WARNING", "yellow")
    else:
        badge("OK", "green")

    if port_res.errors:
        st.error(" | ".join(port_res.errors))
    if port_res.warnings:
        st.warning(" | ".join(port_res.warnings))

st.divider()

# ---------- unlock leverage control (UI only) ----------
unlock_allowed = "LOCK_UNLOCK_LEVERAGE_CONDITION_NOT_MET" not in port_res.locks
colU1, colU2 = st.columns([1.0, 3.0])
with colU1:
    unlock_toggle = st.toggle(
        "Unlock extra leverage",
        value=bool(unlock_requested),
        disabled=not unlock_allowed,
        help="Enabled only after the global equity condition is met (e.g., +50% equity).",
    )
    st.session_state["unlock_requested"] = bool(unlock_toggle)

with colU2:
    if not unlock_allowed:
        st.info("Unlock is locked until equity reaches the configured threshold.")
    else:
        st.success("Unlock condition met. Extra leverage can be enabled.")

st.divider()

# ---------- Trade Intake (Create / Update) ----------
st.subheader("Trade Intake (Create / Update Setup)")

with st.expander("Add / Edit a trade", expanded=True):
    # Select edit target
    trade_ids = ["(new)"] + [t.id for t in trades]
    selected = st.selectbox("Edit existing trade (optional)", options=trade_ids)

    if selected == "(new)":
        current = None
    else:
        current = next((t for t in trades if t.id == selected), None)

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        ticker = st.text_input("Ticker", value=current.ticker if current else "")
        asset_class = st.selectbox(
            "Asset class",
            options=[a.value for a in AssetClass],
            index=[a.value for a in AssetClass].index(current.asset_class.value) if current else 0,
        )
        source = st.selectbox(
            "Source",
            options=[s.value for s in TradeSource],
            index=[s.value for s in TradeSource].index(current.source.value) if current else 0,
        )

    with c2:
        trade_type = st.selectbox(
            "Trade type",
            options=[tt.value for tt in TradeType],
            index=[tt.value for tt in TradeType].index(current.trade_type.value) if current else 0,
        )
        entry = st.number_input("Entry", min_value=0.0001, value=float(current.entry) if current else 1.0, step=0.1, format="%.4f")
        stop = st.number_input("Stop", min_value=0.0001, value=float(current.stop) if current else 0.9, step=0.1, format="%.4f")

    with c3:
        be = st.number_input("Break-even (BE)", min_value=0.0001, value=float(current.be) if current else 1.0, step=0.1, format="%.4f")
        capital = st.number_input("Capital assigned (USD)", min_value=1.0, value=float(current.capital_assigned_usd) if current else 100.0, step=10.0)
        status = st.selectbox(
            "Status",
            options=[s.value for s in TradeStatus],
            index=[s.value for s in TradeStatus].index(current.status.value) if current else [s.value for s in TradeStatus].index(TradeStatus.PLANNED.value),
        )

    with c4:
        entered = st.checkbox("Entered?", value=bool(current.entered) if current else False)
        notes = st.text_area("Notes", value=current.notes if current else "", height=110)

    st.markdown("### Targets (multi-target)")
    st.caption("Provide at least one target. size_pct must sum to <= 1.0")

    # Target editor (simple: up to 3 rows in MVP UI)
    default_targets = current.targets if current else []
    def_t = default_targets + [None] * (3 - len(default_targets))
    rows = []
    for i in range(3):
        t = def_t[i]
        tc1, tc2, tc3 = st.columns([1.0, 1.0, 1.0])
        with tc1:
            tname = st.text_input(f"Target name #{i+1}", value=(t.target_name if t else f"T{i+1}"), key=f"tname_{i}_{selected}")
        with tc2:
            tprice = st.number_input(
                f"Target price #{i+1}",
                min_value=0.0,
                value=float(t.price) if t else 0.0,
                step=0.1,
                format="%.4f",
                key=f"tprice_{i}_{selected}",
            )
        with tc3:
            tsp = st.number_input(
                f"Size pct #{i+1}",
                min_value=0.0,
                max_value=1.0,
                value=float(t.size_pct) if t else (1.0 if i == 0 else 0.0),
                step=0.05,
                key=f"tsp_{i}_{selected}",
            )
        if tprice and tsp:
            rows.append((tname.strip(), float(tprice), float(tsp)))

    save_btn = st.button("Save setup (persist)", type="primary")

    if save_btn:
        # Global locks: block new entries if market mode / PAUSE etc.
        if "LOCK_NEW_ENTRIES_MARKET_MODE" in port_res.locks:
            st.error("New entries are locked by Market Mode. You can manage existing positions only.")
        elif any("PAUSED" in x for x in port_res.locks):
            st.error("Plan is PAUSED. New entries are blocked.")
        else:
            try:
                trade = current if current else Trade(
                    ticker=ticker,
                    asset_class=AssetClass(asset_class),
                    source=TradeSource(source),
                    trade_type=TradeType(trade_type),
                    entry=entry,
                    stop=stop,
                    be=be,
                    capital_assigned_usd=capital,
                )

                # Apply fields (even for existing)
                trade.ticker = ticker
                trade.asset_class = AssetClass(asset_class)
                trade.source = TradeSource(source)
                trade.trade_type = TradeType(trade_type)
                trade.entry = float(entry)
                trade.stop = float(stop)
                trade.be = float(be)
                trade.capital_assigned_usd = float(capital)
                trade.status = TradeStatus(status)
                trade.entered = bool(entered)
                trade.notes = notes

                # Targets
                targets: List[TradeTarget] = []
                for (nm, pr, sp) in rows:
                    targets.append(TradeTarget(trade_id=trade.id, target_name=nm, price=pr, size_pct=sp))
                trade.targets = targets

                # Rule 8 lock (Daniel after entered) — block stop/targets edits if already entered
                if current and current.source == TradeSource.DANIEL and current.entered:
                    # If entered already, disallow modifying stop and target structure
                    if abs(current.stop - trade.stop) > 1e-12:
                        raise ValueError("DANIEL rule: stop cannot be edited after Entered=True.")
                    if len(current.targets) != len(trade.targets):
                        raise ValueError("DANIEL rule: targets cannot be edited after Entered=True.")
                    # Basic compare prices
                    for old, new in zip(current.targets, trade.targets):
                        if abs(old.price - new.price) > 1e-12:
                            raise ValueError("DANIEL rule: target prices cannot be edited after Entered=True.")

                # Per-trade validation (risk per trade etc.)
                res = validate_trade_setup(trade, settings)
                if res.errors:
                    st.error(" | ".join(res.errors))
                else:
                    with get_session() as session:
                        TradesRepo(session).upsert_trade(trade)
                    st.success("Trade saved.")
                    st.rerun()

            except Exception as e:
                st.error(f"Save failed: {e}")

st.divider()

# ---------- Trades Table ----------
st.subheader("Trades Table")

filter_col1, filter_col2, filter_col3 = st.columns(3)
with filter_col1:
    status_filter = st.multiselect("Filter by status", options=[s.value for s in TradeStatus], default=[s.value for s in TradeStatus])
with filter_col2:
    asset_filter = st.multiselect("Filter by asset class", options=[a.value for a in AssetClass], default=[a.value for a in AssetClass])
with filter_col3:
    source_filter = st.multiselect("Filter by source", options=[s.value for s in TradeSource], default=[s.value for s in TradeSource])

view = [t for t in trades if t.status.value in status_filter and t.asset_class.value in asset_filter and t.source.value in source_filter]

rows_out = []
for t in view:
    m = calc_trade_metrics(t)

    snap = snapshots.get(t.ticker)
    last_close = snap.last_close if snap else None
    last_date = snap.last_date if snap else None
    stale = bool(snap.is_stale) if snap else True

    live = calc_live_metrics(t, last_close)

    rows_out.append(
        {
            "id": t.id,
            "ticker": t.ticker,
            "status": t.status.value,
            "type": t.trade_type.value,
            "asset_class": t.asset_class.value,
            "source": t.source.value,
            "entry": t.entry,
            "stop": t.stop,
            "be": t.be,
            "capital_usd": t.capital_assigned_usd,
            "qty": m.quantity,
            "exp_loss": m.expected_loss_usd,
            "exp_gain": m.expected_gain_usd,
            "RR": m.rr_ratio,
            "last_close": last_close,
            "last_date": last_date,
            "stale": stale,
            "unreal_pnl": live.unrealized_pnl_usd,
        }
    )

df = pd.DataFrame(rows_out)

if df.empty:
    st.info("No trades to display.")
else:
    st.dataframe(df, use_container_width=True, hide_index=True)
    dataframe_download_button(df, "trades_view.csv", "Download filtered table (CSV)")

st.divider()

# ---------- Trade actions ----------
st.subheader("Trade Actions (Mark Entered / Move to BE / Close / Cancel)")

if not trades:
    st.info("No trades available.")
else:
    trade_map = {t.id: t for t in trades}
    chosen_id = st.selectbox("Select trade", options=list(trade_map.keys()))
    t = trade_map[chosen_id]

    act1, act2, act3, act4 = st.columns(4)

    with act1:
        if st.button("Mark Entered", disabled=("LOCK_NEW_ENTRIES_MARKET_MODE" in port_res.locks) or any("PAUSED" in x for x in port_res.locks)):
            if not t.entered:
                t.entered = True
                t.status = TradeStatus.ACTIVE
                t.entered_at = datetime.now(timezone.utc)
                with get_session() as session:
                    TradesRepo(session).upsert_trade(t)
                st.success("Trade marked as Entered (ACTIVE).")
                st.rerun()

    with act2:
        if st.button("Move to BE"):
            # MVP: set status=BE; optionally user can later set stop=be via edit (unless DANIEL entered)
            t.status = TradeStatus.BE
            with get_session() as session:
                TradesRepo(session).upsert_trade(t)
            st.success("Trade status set to BE.")
            st.rerun()

    with act3:
        if st.button("Close Trade"):
            # Close at last_close if available (auditable default). Later we can prompt user to input fill price.
            snap = snapshots.get(t.ticker)
            close_price = snap.last_close if snap else None
            if close_price is None:
                st.error("No price available to close this trade (daily close missing).")
            else:
                from core.calculations import calc_quantity, calc_unrealized_pnl

                qty = calc_quantity(t.capital_assigned_usd, t.entry)
                realized = calc_unrealized_pnl(t.trade_type, t.entry, close_price, qty)

                t.status = TradeStatus.CLOSED
                t.closed_at = datetime.now(timezone.utc)
                t.close_price = float(close_price)
                t.realized_pnl_usd = float(realized)

                with get_session() as session:
                    TradesRepo(session).upsert_trade(t)

                st.success(f"Trade closed at {close_price:.4f}. Realized PnL: {realized:.2f} USD")
                st.rerun()

    with act4:
        if st.button("Cancel Trade"):
            t.status = TradeStatus.CANCELLED
            with get_session() as session:
                TradesRepo(session).upsert_trade(t)
            st.success("Trade cancelled.")
            st.rerun()

