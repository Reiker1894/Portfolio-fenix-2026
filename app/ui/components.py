from __future__ import annotations

import pandas as pd
import streamlit as st


def badge(text: str, color: str = "gray") -> None:
    colors = {
        "green": "#16a34a",
        "yellow": "#ca8a04",
        "red": "#dc2626",
        "gray": "#6b7280",
        "blue": "#2563eb",
    }
    c = colors.get(color, colors["gray"])
    st.markdown(
        f"""
        <span style="
            display:inline-block;
            padding:0.20rem 0.55rem;
            border-radius:999px;
            background:{c};
            color:white;
            font-size:0.85rem;
            font-weight:600;
        ">{text}</span>
        """,
        unsafe_allow_html=True,
    )


def dataframe_download_button(df: pd.DataFrame, filename: str, label: str = "Download CSV") -> None:
    csv = df.to_csv(index=False).encode("utf-8")
    st.download_button(label=label, data=csv, file_name=filename, mime="text/csv")

