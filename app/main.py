from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st
from core.config import APP_NAME, DEFAULT_LAYOUT, DEFAULT_PAGE_TITLE




import streamlit as st

from core.config import APP_NAME, DEFAULT_LAYOUT, DEFAULT_PAGE_TITLE


st.set_page_config(page_title=DEFAULT_PAGE_TITLE, layout=DEFAULT_LAYOUT)

st.title(APP_NAME)
st.subheader("Strategy-first risk & execution dashboard (MVP)")

st.markdown(
    """
Welcome to **Portfolio Fenix 2026**.

This application is designed to enforce strict, auditable trading discipline:
- Percentage-based risk and leverage rules  
- Multi-target trade planning and tracking  
- Portfolio-level locks (PAUSE, market mode, drawdown limits)  
- Daily price history persistence (Yahoo Finance via yfinance)  

Use the pages on the left to configure settings and manage your portfolio.
"""
)

