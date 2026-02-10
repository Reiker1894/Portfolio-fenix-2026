
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st
from core.config import APP_NAME, DEFAULT_LAYOUT, DEFAULT_PAGE_TITLE


import streamlit as st

from core.config import APP_NAME
from core.models import Settings, MarketMode
from db.database import get_session
from db.repositories import SettingsRepo

st.set_page_config(page_title=f"{APP_NAME} - Settings", layout="wide")
st.title("Settings")

with get_session() as session:
    repo = SettingsRepo(session)
    settings = repo.get()

st.caption("All controls are persisted in SQLite. Changes take effect immediately.")

with st.form("settings_form"):
    col1, col2, col3 = st.columns(3)

    with col1:
        initial_margin_usd = st.number_input("Initial margin (USD)", min_value=1.0, value=float(settings.initial_margin_usd), step=10.0)
        risk_per_trade_pct = st.slider("Max risk per trade (% of initial margin)", 1, 50, int(settings.risk_per_trade_pct * 100)) / 100.0
        max_plan_drawdown_pct = st.slider("Max plan drawdown (% of initial margin)", 1, 90, int(settings.max_plan_drawdown_pct * 100)) / 100.0

    with col2:
        max_leverage_available = st.number_input("Max leverage available (theoretical)", min_value=1.0, value=float(settings.max_leverage_available), step=1.0)
        max_leverage_allowed = st.number_input("Max leverage allowed (until unlock)", min_value=1.0, value=float(settings.max_leverage_allowed), step=1.0)
        unlock_equity_gain_pct = st.slider("Unlock condition: equity gain (%)", 1, 200, int(settings.unlock_equity_gain_pct * 100)) / 100.0

    with col3:
        market_mode = st.selectbox("Market mode", options=[m.value for m in MarketMode], index=[m.value for m in MarketMode].index(settings.market_mode.value))
        daily_price_refresh = st.checkbox("Daily price refresh (Yahoo Finance)", value=bool(settings.daily_price_refresh))
        price_refresh_days = st.number_input("Refresh frequency (days)", min_value=1, max_value=30, value=int(settings.price_refresh_days), step=1)
        history_years = st.number_input("Store daily history (years)", min_value=1, max_value=20, value=int(settings.history_years), step=1)

    st.divider()
    crypto_max_pct = st.slider("Crypto max exposure (% of initial margin)", 1, 50, int(settings.crypto_max_pct_of_margin * 100)) / 100.0
    crypto_swing_pct = st.slider("Crypto swing reserved (% of initial margin)", 1, 50, int(settings.crypto_swing_reserved_pct_of_margin * 100)) / 100.0
    allow_trailing_for_daniel = st.checkbox("Allow trailing for DANIEL trades (after entered)", value=bool(settings.allow_trailing_for_daniel))

    milestone_values_usd_raw = st.text_input(
        "Milestones (USD) - comma separated",
        value=", ".join(str(int(x)) for x in settings.milestone_values_usd),
        help="Example: 8000, 80000",
    )

    saved = st.form_submit_button("Save settings")

if saved:
    try:
        milestones = []
        for x in milestone_values_usd_raw.split(","):
            x = x.strip()
            if x:
                milestones.append(float(x))
        new_settings = Settings(
            initial_margin_usd=initial_margin_usd,
            max_leverage_available=max_leverage_available,
            max_leverage_allowed=max_leverage_allowed,
            unlock_equity_gain_pct=unlock_equity_gain_pct,
            risk_per_trade_pct=risk_per_trade_pct,
            max_plan_drawdown_pct=max_plan_drawdown_pct,
            market_mode=MarketMode(market_mode),
            milestone_values_usd=milestones,
            daily_price_refresh=daily_price_refresh,
            price_refresh_days=price_refresh_days,
            history_years=history_years,
            allow_trailing_for_daniel=allow_trailing_for_daniel,
            crypto_max_pct_of_margin=crypto_max_pct,
            crypto_swing_reserved_pct_of_margin=crypto_swing_pct,
        )
        with get_session() as session:
            SettingsRepo(session).save(new_settings)
        st.success("Settings saved.")
        st.rerun()
    except Exception as e:
        st.error(f"Failed to save settings: {e}")

