from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st
import pandas as pd

from core.models import EventType, PlanEvent, TradeStatus
from db.database import get_session
from db.repositories import SettingsRepo, TradesRepo, EventsRepo
from core.validations import compute_realized_pnl_usd, compute_equity_usd

st.set_page_config(page_title="Milestones & Withdrawals", layout="wide")
st.title("Milestones & Withdrawals")

with get_session() as session:
    settings = SettingsRepo(session).get()
    trades = TradesRepo(session).list_trades()
    events_repo = EventsRepo(session)
    events = events_repo.list_events()

# Equity (daily prices not required here; only realized + initial)
realized = compute_realized_pnl_usd(trades)
equity = compute_equity_usd(settings, realized, 0.0)

st.metric("Equity (USD) [realized-only]", f"{equity:,.2f}")
st.caption("For MVP this page uses realized-only equity. Later we will include unrealized + daily prices.")

milestones = sorted(settings.milestone_values_usd)
st.write("Configured milestones (USD):", milestones)

# Helper: which milestones are already recorded
recorded = set(e.milestone_value_usd for e in events if e.event_type == EventType.MILESTONE and e.milestone_value_usd is not None)
available_to_record = [m for m in milestones if m not in recorded and equity >= m]

st.divider()
st.subheader("Record Milestone")

if not available_to_record:
    st.info("No milestone can be recorded right now (equity below milestones or already recorded).")
else:
    with st.form("milestone_form"):
        ms = st.selectbox("Milestone to record", options=available_to_record)
        notes = st.text_input("Notes (optional)", value="")
        ok = st.form_submit_button("Record milestone")
    if ok:
        e = PlanEvent(event_type=EventType.MILESTONE, milestone_value_usd=float(ms), notes=notes)
        with get_session() as session:
            EventsRepo(session).add_event(e)
        st.success("Milestone recorded.")
        st.rerun()

st.divider()
st.subheader("Register Withdrawal")

# Rule: withdrawals allowed only if there is a recorded milestone that has not been "withdrawn against".
# MVP simplification: if there exists at least one milestone event, allow withdrawals; later we'll tie amount constraints.
has_any_milestone = any(e.event_type == EventType.MILESTONE for e in events)

if not has_any_milestone:
    st.warning("Withdrawals are locked: no recorded milestone yet.")
else:
    with st.form("withdrawal_form"):
        amount = st.number_input("Withdrawal amount (USD)", min_value=1.0, value=100.0, step=10.0)
        notes = st.text_input("Notes", value="")
        ok2 = st.form_submit_button("Register withdrawal")
    if ok2:
        e = PlanEvent(event_type=EventType.WITHDRAWAL, amount_usd=float(amount), notes=notes)
        with get_session() as session:
            EventsRepo(session).add_event(e)
        st.success("Withdrawal registered.")
        st.rerun()

st.divider()
st.subheader("Events Log")

if not events:
    st.info("No events yet.")
else:
    df = pd.DataFrame(
        [
            {
                "id": e.id,
                "type": e.event_type.value,
                "amount_usd": e.amount_usd,
                "milestone_value_usd": e.milestone_value_usd,
                "created_at": e.created_at.isoformat(),
                "notes": e.notes,
            }
            for e in events
        ]
    ).sort_values("created_at", ascending=False)

    st.dataframe(df, use_container_width=True, hide_index=True)

