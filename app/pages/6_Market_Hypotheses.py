from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

st.set_page_config(page_title="Market Hypotheses", layout="wide")
st.title("Market Hypotheses (Draft)")

st.info("Phase 2: store hypotheses per sector + attach indicators (put/call, breadth, VIX, etc.).")
st.text_area("Hypothesis text (draft)", height=200)
st.button("Save (Phase 2)")

