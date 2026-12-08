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
    st.session_state.pop("chosen_csv", None)


def get_saved_csvs():
    """Return saved CSV recordings sorted newest first."""
    if not DATA_DIR.exists():
        return []
    found = []
    for p in DATA_DIR.glob("*.csv"):
        try:
            found.append((p.stat().st_mtime, p))
        except FileNotFoundError:  # deleted between listing and reading
            pass
    return [p for _, p in sorted(found, key=lambda x: x[0], reverse=True)]


@st.fragment(run_every=2)
def watch_data_dir():
    """Poll the data folder and rerun the page when a new recording arrives."""
    files = get_saved_csvs()
    latest = files[0].stat().st_mtime if files else None
    if latest != st.session_state.get("_latest_csv_mtime"):
        st.session_state["_latest_csv_mtime"] = latest
        if files:
            st.session_state["chosen_csv"] = files[0]
        else:
            st.session_state.pop("chosen_csv", None)
        st.rerun()


# ---------- Sidebar: choose the recording ----------
st.sidebar.header("Recording")
upload = st.sidebar.file_uploader("Upload a CSV (columns: ms,value)", type="csv")
saved = get_saved_csvs()
st.session_state.setdefault(
    "_latest_csv_mtime", saved[0].stat().st_mtime if saved else None
)

if upload is not None:
    upload.seek(0)
    source, name = upload, upload.name
elif saved:
    watch_data_dir()
    if st.session_state.get("chosen_csv") not in saved:
        st.session_state["chosen_csv"] = saved[0]
    chosen = st.sidebar.selectbox(
        "...or pick one from the data folder (newest first)",
        saved,
        format_func=lambda p: p.name,
        key="chosen_csv",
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
    watch_data_dir()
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
