"""Pulse signal processing, shared by app.py (website) and process_pulse.py (command line).

Steps (same as the original process_pulse.py):
  1. resample the recording to an even 100 Hz time grid
  2. flag clipped samples (stuck at the bottom or top of the ADC range)
  3. limit movement spikes (values beyond the 2nd/98th percentile are pulled in)
  4. band-pass filter, zero-phase
  5. detect beats, drop beats whose spacing does not fit their neighbours,
     and estimate BPM (from the beats, cross-checked by autocorrelation)

The raw data is never changed.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from scipy.signal import butter, correlate, filtfilt, find_peaks

FS = 100.0  # working sample rate (Hz)
LOW_HZ, HIGH_HZ = 0.7, 3.0  # pulse band: 42 to 180 BPM
CLIP_LOW, CLIP_HIGH = 30, 3350  # values at or beyond these count as clipped

# Quality rules. These are adjustable defaults, not medical criteria.
MIN_SECONDS = 5.0  # shortest recording (or time range) that can be analysed
CLIP_WARN_PCT = 30.0  # warn above this share of clipped samples (as in the old script)
CLIP_BAD_PCT = 10.0  # label the reading "bad" above this share
AGREE_TOL = 0.15  # beats and autocorrelation may differ by this fraction


class AnalysisError(Exception):
    """The recording cannot be analysed. The message is meant for the user."""


@dataclass
class Result:
    grid: np.ndarray  # time of each resampled sample (s)
    raw: np.ndarray  # resampled raw signal
    clipped: np.ndarray  # True where the sample is clipped
    clip_pct: float  # share of clipped samples (%)
    filt: np.ndarray  # filtered signal
    peaks: np.ndarray  # sample index of each detected beat
    peak_t: np.ndarray  # time of each detected beat (s)
    iv_all: np.ndarray  # all beat-to-beat intervals (s)
    ok: np.ndarray  # True for the intervals that were accepted
    bpm_beats: float  # BPM from the accepted intervals (nan if not possible)
    bpm_autocorr: float  # BPM from autocorrelation (nan if not possible)
    low_hz: float
    high_hz: float
    warnings: list = field(default_factory=list)

    @property
    def intervals_used(self):
        return int(self.ok.sum())


def load_csv(source):
    """Read a recording with the columns ms,value.

    Bad lines (for example text printed by mpremote) are skipped.
    """
    df = pd.read_csv(source, on_bad_lines="skip")
    if not {"ms", "value"}.issubset(df.columns):
        raise AnalysisError("The CSV needs the columns 'ms' and 'value'.")
    df = df[["ms", "value"]].apply(pd.to_numeric, errors="coerce").dropna()
    df = df.drop_duplicates("ms").sort_values("ms").reset_index(drop=True)
    if len(df) < 2:
        raise AnalysisError("The CSV has no usable rows.")
    return df


def analyze(
    df,
    start=0.0,
    end=None,
    low_hz=LOW_HZ,
    high_hz=HIGH_HZ,
    clip_low=CLIP_LOW,
    clip_high=CLIP_HIGH,
):
    """Process one recording (a DataFrame from load_csv) and return a Result."""
    if not 0 < low_hz < high_hz < FS / 2:
        raise AnalysisError(
            "The band-pass limits must satisfy 0 < low < high < %.0f Hz." % (FS / 2)
        )

    # ---------- 1. Select the time range and resample ----------
    t = df["ms"].to_numpy() / 1000.0
    v = df["value"].to_numpy(dtype=float)
    if end is None:
        end = t.max()
    keep = (t >= start) & (t <= end)
    t, v = t[keep], v[keep]
    if len(t) < 2 or t[-1] - t[0] < MIN_SECONDS:
        raise AnalysisError(
            "Not enough data in that time range (need at least %.0f seconds)."
            % MIN_SECONDS
        )

    grid = np.arange(t[0], t[-1], 1.0 / FS)
    raw = np.interp(grid, t, v)

    # ---------- 2. Clipping ----------
    clipped = (raw <= clip_low) | (raw >= clip_high)
    clip_pct = 100.0 * clipped.mean()

    # ---------- 3. Limit movement spikes ----------
    low_v, high_v = np.percentile(raw, [2, 98])
    limited = np.clip(raw, low_v, high_v)

    # ---------- 4. Band-pass filter ----------
    b, a = butter(2, [low_hz / (FS / 2), high_hz / (FS / 2)], btype="band")
    filt = filtfilt(b, a, limited - limited.mean())

    # ---------- 5. Beats and BPM ----------
    warnings = []
    peaks, _ = find_peaks(filt, distance=int(0.4 * FS), prominence=0.4 * np.std(filt))
    peak_t = grid[peaks]
    iv_all = np.diff(peak_t)
    ok = np.zeros(len(iv_all), dtype=bool)
    bpm_beats = float("nan")

    if len(peaks) < 4:
        warnings.append(
            "Fewer than 4 beats found. The signal is too weak or too noisy to analyse."
        )
    else:
        # Keep an interval only if it is plausible AND close to the median of its neighbours
        local_med = (
            pd.Series(iv_all).rolling(9, center=True, min_periods=3).median().to_numpy()
        )
        ok = (
            (iv_all >= 0.33)
            & (iv_all <= 1.5)
            & (iv_all >= 0.75 * local_med)
            & (iv_all <= 1.25 * local_med)
        )
        if ok.sum() < 3:
            warnings.append("Beat intervals are not regular enough to estimate BPM.")
        else:
            bpm_beats = 60.0 / np.median(iv_all[ok])

    # Cross-check: autocorrelation (how long until the signal repeats itself)
    bpm_ac = float("nan")
    x = filt - filt.mean()
    ac = correlate(x, x, mode="full", method="fft")[len(x) - 1 :]
    if ac[0] > 0:
        ac = ac / ac[0]
        lo_lag, hi_lag = int(0.33 * FS), int(1.5 * FS)
        seg = ac[lo_lag:hi_lag]
        ac_peaks, _ = find_peaks(seg)
        if len(ac_peaks):
            tall = seg[ac_peaks].max()
            # shortest period that is nearly as strong
            first = ac_peaks[seg[ac_peaks] >= 0.85 * tall][0]
            bpm_ac = 60.0 / ((first + lo_lag) / FS)

    # ---------- Warnings ----------
    if clip_pct > CLIP_WARN_PCT:
        warnings.append(
            "More than %.0f %% of the samples are clipped. The filtered curve is a "
            "smoothed estimate: beat timing survives, the original beat shape does not."
            % CLIP_WARN_PCT
        )
    if not np.isnan(bpm_beats) and (
        np.isnan(bpm_ac) or abs(bpm_beats - bpm_ac) > AGREE_TOL * bpm_beats
    ):
        warnings.append(
            "The two BPM estimates disagree by more than %.0f %%. Check the graph, "
            "and compare with your real pulse." % (AGREE_TOL * 100)
        )

    return Result(
        grid=grid,
        raw=raw,
        clipped=clipped,
        clip_pct=clip_pct,
        filt=filt,
        peaks=peaks,
        peak_t=peak_t,
        iv_all=iv_all,
        ok=ok,
        bpm_beats=bpm_beats,
        bpm_autocorr=bpm_ac,
        low_hz=low_hz,
        high_hz=high_hz,
        warnings=warnings,
    )


def quality(res):
    """Label a result: ("bad" | "uncertain" | "good", short reason)."""
    if res.clip_pct > CLIP_BAD_PCT:
        return "bad", "%.0f %% of the samples are clipped" % res.clip_pct
    if np.isnan(res.bpm_beats):
        return "bad", "no reliable beats were found"
    if (
        np.isnan(res.bpm_autocorr)
        or abs(res.bpm_beats - res.bpm_autocorr) > AGREE_TOL * res.bpm_beats
    ):
        return "uncertain", "the two BPM estimates disagree by more than %.0f %%" % (
            AGREE_TOL * 100
        )
    return "good", "few clipped samples and the two BPM estimates agree"


def to_dataframe(res):
    """The processed signal as a table (for display and CSV download)."""
    beat = np.zeros(len(res.grid), dtype=int)
    beat[res.peaks] = 1
    return pd.DataFrame(
        {
            "time_s": res.grid,
            "raw": res.raw.round(0),
            "filtered": res.filt.round(1),
            "beat": beat,
            "clipped": res.clipped.astype(int),
        }
    )


def make_figure(res, fig=None):
    """Draw the three-panel graph. Pass your own figure, or get a new one back."""
    if fig is None:
        fig = Figure(figsize=(11, 9))
    ax1, ax2, ax3 = fig.subplots(3, 1, sharex=True)

    ax1.plot(res.grid, res.raw, color="0.6", linewidth=0.8)
    ax1.plot(
        res.grid[res.clipped],
        res.raw[res.clipped],
        ".",
        color="tab:red",
        markersize=2,
        label="clipped (%.0f %%)" % res.clip_pct,
    )
    ax1.set_title("Raw signal (as recorded)")
    ax1.set_ylabel("ADC value")
    ax1.legend(loc="upper right")
    ax1.grid(True, alpha=0.3)

    ax2.plot(res.grid, res.filt, color="tab:blue", linewidth=1.2)
    ax2.plot(
        res.grid[res.peaks],
        res.filt[res.peaks],
        "v",
        color="tab:red",
        markersize=6,
        label="detected beats",
    )
    ax2.set_title(
        "Filtered signal (band-pass %.1f-%.1f Hz, spikes limited), with detected beats"
        % (res.low_hz, res.high_hz)
    )
    ax2.set_ylabel("Amplitude")
    ax2.legend(loc="upper right")
    ax2.grid(True, alpha=0.3)

    if len(res.iv_all):
        ok = res.ok
        mid_t = (res.peak_t[1:] + res.peak_t[:-1]) / 2
        bpm_inst = 60.0 / res.iv_all
        smooth = pd.Series(bpm_inst[ok]).rolling(7, center=True, min_periods=1).median()
        ax3.plot(
            mid_t[~ok],
            bpm_inst[~ok],
            "x",
            color="0.7",
            markersize=5,
            label="rejected interval",
        )
        ax3.plot(mid_t[ok], bpm_inst[ok], ".", color="0.5", label="accepted, per beat")
        ax3.plot(
            mid_t[ok],
            smooth,
            color="tab:red",
            linewidth=1.5,
            label="smoothed (median of 7)",
        )
        ax3.legend(loc="upper right")
    ax3.set_title(
        "Heart rate estimate (median %.0f BPM from beats, %.0f BPM from autocorrelation)"
        % (res.bpm_beats, res.bpm_autocorr)
    )
    ax3.set_ylabel("BPM")
    ax3.set_xlabel("Seconds")
    ax3.grid(True, alpha=0.3)

    fig.tight_layout()
    return fig
