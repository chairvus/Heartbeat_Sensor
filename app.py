"""Pulse Monitor website.

Run:   streamlit run app.py
Then open the Local URL (this computer) or the Network URL (Android phone on the
same Wi-Fi) that Streamlit prints in the terminal.
"""

from pathlib import Path

import numpy as np
import streamlit as st

import pulse_core as pc

DATA_DIR = Path(__file__).parent / "data"

st.set_page_config(page_title="Pulse Monitor", layout="wide")
st.title("Pulse Monitor")
st.caption(
    "Prototype: shows the recorded sensor signal and an estimated heart rate. "
    "It is not a medical device."
)


def bpm_text(x):
    return "-" if np.isnan(x) else "%.0f" % x


def delete_files(paths):
    """Delete recordings from the data folder (permanent) and untick the safety box."""
    for p in paths:
        p.unlink(missing_ok=True)
    st.session_state["sure_delete"] = False


# ---------- Sidebar: choose the recording ----------
st.sidebar.header("Recording")
upload = st.sidebar.file_uploader("Upload a CSV (columns: ms,value)", type="csv")
saved = (
    sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if DATA_DIR.exists()
    else []
)

if upload is not None:
    upload.seek(0)
    source, name = upload, upload.name
elif saved:
    chosen = st.sidebar.selectbox(
        "...or pick one from the data folder (newest first)",
        saved,
        format_func=lambda p: p.name,
    )
    st.sidebar.button("Refresh list")  # clicking reruns the page and rescans the folder
    with st.sidebar.expander("Delete recordings"):
        st.caption("Deleting is permanent. There is no recycle bin.")
        sure = st.checkbox("Yes, I want to delete", key="sure_delete")
        st.button(
            "Delete the selected recording",
            on_click=delete_files,
            args=([chosen],),
            disabled=not sure,
        )
        st.button(
            "Delete ALL recordings in the data folder",
            on_click=delete_files,
            args=(saved,),
            disabled=not sure,
        )
    source, name = chosen, chosen.name
else:
    st.info("Upload a CSV recorded by the ESP32, or put CSV files in the data folder.")
    st.stop()

try:
    df = pc.load_csv(source)
except pc.AnalysisError as e:
    st.error(str(e))
    st.stop()

t_min = float(df["ms"].min()) / 1000.0
t_max = float(df["ms"].max()) / 1000.0
if t_max - t_min < pc.MIN_SECONDS:
    st.error("The recording is shorter than %.0f seconds." % pc.MIN_SECONDS)
    st.stop()

start, end = st.sidebar.slider("Time range (s)", t_min, t_max, (t_min, t_max), step=0.5)

# ---------- Sidebar: filter settings ----------
st.sidebar.header("Filter")
low_hz = st.sidebar.number_input("Band-pass low (Hz)", 0.3, 2.0, pc.LOW_HZ, step=0.1)
high_hz = st.sidebar.number_input("Band-pass high (Hz)", 1.0, 5.0, pc.HIGH_HZ, step=0.1)
with st.sidebar.expander("Clipping limits (ADC value)"):
    clip_low = st.number_input("Low limit", 0, 500, pc.CLIP_LOW)
    clip_high = st.number_input("High limit", 2500, 4095, pc.CLIP_HIGH)

# ---------- Analyse ----------
try:
    res = pc.analyze(df, start, end, low_hz, high_hz, clip_low, clip_high)
except pc.AnalysisError as e:
    st.error(str(e))
    st.stop()

label, reason = pc.quality(res)
banner = {"good": st.success, "uncertain": st.warning, "bad": st.error}[label]
banner("%s reading: %s" % (label.capitalize(), reason))

c1, c2, c3, c4 = st.columns(4)
c1.metric("Clipped samples", "%.0f %%" % res.clip_pct)
c2.metric("BPM from beats", bpm_text(res.bpm_beats))
c3.metric("BPM from autocorrelation", bpm_text(res.bpm_autocorr))
c4.metric("Intervals used", "%d of %d" % (res.intervals_used, len(res.iv_all)))

for w in res.warnings:
    st.caption("Note: " + w)

st.pyplot(pc.make_figure(res))

with st.expander("Processed data"):
    out = pc.to_dataframe(res)
    st.dataframe(out, use_container_width=True)
    st.download_button(
        "Download processed CSV",
        out.to_csv(index=False),
        file_name="%s_processed.csv" % Path(name).stem,
        mime="text/csv",
    )

st.caption(
    "The quality label uses adjustable default rules (clipped share, agreement "
    "between the two BPM estimates). They are not medical criteria."
)
