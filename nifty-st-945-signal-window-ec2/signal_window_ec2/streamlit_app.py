"""
Streamlit dashboard to monitor the EC2 runner activity and tail logs.

Usage:
    streamlit run streamlit_app.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List

import pandas as pd
import streamlit as st

LOG_LINE_RE = re.compile(
    r"^(?P<timestamp>[0-9:\-\,\s]+)\s*\|\s*(?P<level>[A-Z]+)\s*\|\s*(?P<logger>[\w\.]+)\s*\|\s*(?P<message>.*)$"
)
DEFAULT_LOG_PATH = Path("nifty_runner.log")


@st.cache_data(show_spinner=False, ttl=5)
def read_log_file(path: Path, max_lines: int = 2000) -> List[str]:
    if not path.is_file():
        return []
    try:
        with path.open("r") as fh:
            lines = fh.readlines()
    except Exception:
        return []
    if max_lines and len(lines) > max_lines:
        return lines[-max_lines:]
    return lines


def parse_log_lines(lines: List[str]) -> pd.DataFrame:
    records = []
    for line in lines:
        match = LOG_LINE_RE.match(line.strip())
        if not match:
            continue
        msg = match.group("message")
        info = {"timestamp": match.group("timestamp"), "level": match.group("level"), "message": msg}
        if "Cycle OK:" in msg or "Cycle failed:" in msg:
            info["cycle_status"] = "success" if "Cycle OK" in msg else "error"
            payload = msg.split(":", 1)[-1].strip()
            try:
                info["details"] = json.loads(payload)
            except json.JSONDecodeError:
                info["details"] = payload
        records.append(info)
    if not records:
        return pd.DataFrame(columns=["timestamp", "level", "message", "cycle_status", "details"])
    return pd.DataFrame.from_records(records)


def main():
    st.set_page_config(page_title="NIFTY Strategy Monitor", layout="wide")
    st.title("📈 NIFTY Strategy Monitor")
    st.caption("Live view of runner cycles and logs. Click **Refresh now** to pull the latest entries.")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        log_path_input = st.text_input("Log file path", value=str(DEFAULT_LOG_PATH.resolve()))
    with col2:
        tail_lines = int(st.number_input("Tail lines", min_value=50, max_value=5000, value=400, step=50))
    with col3:
        st.caption("Use Streamlit's rerun button or schedule refresh via the UI menu.")

    if st.button("Refresh now"):
        read_log_file.clear()
        rerun = getattr(st, "rerun", None) or getattr(st, "experimental_rerun", None)
        if rerun:
            rerun()

    log_path = Path(log_path_input)
    raw_lines = read_log_file(log_path, max_lines=tail_lines)
    df = parse_log_lines(raw_lines)
    for required_col in ("cycle_status", "message"):
        if required_col not in df.columns:
            df[required_col] = None

    latest_cycle = df[df["cycle_status"].notna()].tail(1)
    with st.container():
        st.subheader("Latest Cycle")
        cols = st.columns(3)
        if latest_cycle.empty:
            cols[0].metric("Last Run", "N/A")
            cols[1].metric("Status", "No data")
            cols[2].metric("Note", "-")
        else:
            cycle_row = latest_cycle.iloc[0]
            status = "Success" if cycle_row["cycle_status"] == "success" else "Error"
            note = cycle_row.get("details")
            if isinstance(note, dict):
                note = note.get("note") or json.dumps(note)
            cols[0].metric("Last Run", cycle_row["timestamp"])
            cols[1].metric("Status", status)
            cols[2].metric("Note", note if note else "-")

    st.subheader("Cycle Timeline")
    if df.empty:
        st.info("No log entries could be parsed yet. Wait for the runner to emit logs.")
    else:
        cycle_df = df[df["message"].str.contains("Cycle", na=False)].copy()
        cycle_df = cycle_df[["timestamp", "level", "message"]].tail(100)
        cycle_df.rename(columns={"timestamp": "Timestamp", "level": "Level", "message": "Message"}, inplace=True)
        st.dataframe(cycle_df, use_container_width=True)

    st.subheader("Raw Log Tail")
    if not raw_lines:
        st.warning("Log file missing or empty.")
    else:
        st.code("".join(raw_lines[-tail_lines:]), language="text")


if __name__ == "__main__":
    main()
