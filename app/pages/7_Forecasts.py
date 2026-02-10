from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

st.set_page_config(page_title="Forecasts", layout="wide")
st.title("Forecasts (Draft)")

st.info("Phase 2: time-series forecasting (3–6 months) + probability of targets using distributions/classifiers.")
st.markdown("- Model registry\n- Backtest & calibration\n- Probabilistic target hit estimates")

