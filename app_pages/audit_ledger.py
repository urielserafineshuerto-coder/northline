"""Audit ledger: SHA-256 hash chain with CSV/JSONL export."""

from __future__ import annotations

import json

import streamlit as st

from northline.config import load_settings
from northline.ledger import Ledger

settings = load_settings()
ledger = Ledger(settings.ledger_db_path)
result = ledger.verify()
entries = ledger.export()
ledger.close()

c1, c2 = st.columns(2)
c1.metric("Chain status", "OK" if result.ok else "BROKEN")
c2.metric("Entries", result.entries)
if not result.ok:
    st.error(result.error, icon=":material/error:")

kind_filter = st.text_input("Filter by kind", value="", key="ledger_filter")
rows = [e for e in entries if not kind_filter or e["kind"] == kind_filter.strip()]
if rows:
    st.dataframe(rows, width="stretch", hide_index=True)
else:
    st.info("Ledger is empty. Run `python -m northline init-ledger` to seed it.", icon=":material/info:")

col1, col2 = st.columns(2)
with col1:
    st.download_button(
        "Export JSONL",
        data="\n".join(json.dumps(e, default=str) for e in entries),
        file_name="northline_ledger.jsonl",
        mime="application/json",
        key="export_jsonl",
    )
with col2:
    csv_lines = ["seq,ts,kind,prev_hash,hash"]
    csv_lines += [f"{e['seq']},{e['ts']},{e['kind']},{e['prev_hash']},{e['hash']}" for e in entries]
    st.download_button(
        "Export CSV",
        data="\n".join(csv_lines),
        file_name="northline_ledger.csv",
        mime="text/csv",
        key="export_csv",
    )
