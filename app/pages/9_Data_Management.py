from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from db.database import get_session
from core.services.io_export_import import export_all_to_zip_bytes, import_all_from_zip_bytes

st.set_page_config(page_title="Data Management", layout="wide")
st.title("Data Management (Export / Import)")

st.subheader("Export")
st.caption("Exports settings, trades, targets, events, and daily snapshots into a single ZIP archive.")

with get_session() as session:
    zip_bytes = export_all_to_zip_bytes(session)

st.download_button(
    label="Download full export (ZIP)",
    data=zip_bytes,
    file_name="fenix_export.zip",
    mime="application/zip",
)

st.divider()
st.subheader("Import")
st.caption("Import a previously exported ZIP. Use Dry-run to validate without modifying the database.")

uploaded = st.file_uploader("Upload fenix_export.zip", type=["zip"])

mode = st.radio("Import mode", options=["merge", "replace"], index=0, horizontal=True)
dry_run = st.checkbox("Dry-run (no DB writes)", value=True)

if uploaded is not None:
    zip_in = uploaded.read()

    if st.button("Validate / Import"):
        with get_session() as session:
            report = import_all_from_zip_bytes(session, zip_in, mode=mode, dry_run=dry_run)

        if report.ok:
            st.success("Import validation OK." if dry_run else "Import completed successfully.")
            st.json(report.counts)
        else:
            st.error("Import failed.")
            st.json({"counts": report.counts, "errors": report.errors})

