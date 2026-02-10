from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

st.set_page_config(page_title="Market Analysis", layout="wide")
st.title("Market Analysis (Draft)")

st.info("Phase 2: FRED API + macro indicators + curated research sources.")
st.markdown("- FRED connector (rates, CPI, unemployment)\n- Yield curve dashboard\n- Economic regime classifier (later)")

