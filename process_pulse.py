"""Pre-process a raw pulse recording and draw a cleaner graph (command-line version).

The processing itself lives in pulse_core.py, which the website (app.py) also uses.
The raw data is never changed. The graph shows the raw signal in grey and the
filtered signal on top, and the title says the signal is filtered.

Usage:
    python process_pulse.py pulse_raw.csv
    python process_pulse.py pulse_raw.csv --start 10 --end 40
"""

import argparse

import matplotlib.pyplot as plt
import numpy as np

import pulse_core as pc

parser = argparse.ArgumentParser()
parser.add_argument("path", nargs="?", default="pulse_raw.csv")
parser.add_argument("--start", type=float, default=0.0, help="first second to analyse")
parser.add_argument("--end", type=float, default=None, help="last second to analyse")
args = parser.parse_args()

try:
    df = pc.load_csv(args.path)
    res = pc.analyze(df, start=args.start, end=args.end)
except pc.AnalysisError as e:
    raise SystemExit(str(e))

# Same behaviour as before: stop if no BPM could be estimated
if np.isnan(res.bpm_beats):
    raise SystemExit(res.warnings[0])

print(
    "Analysed: %.1f s to %.1f s (%.1f s)"
    % (res.grid[0], res.grid[-1], res.grid[-1] - res.grid[0])
)
print("Clipped samples: %.1f %%" % res.clip_pct)
print(
    "Beats found: %d  (intervals used: %d of %d)"
    % (len(res.peaks), res.intervals_used, len(res.iv_all))
)
iv_good = res.iv_all[res.ok]
print(
    "BPM from beats:           median %.0f  (range %.0f to %.0f)"
    % (res.bpm_beats, 60.0 / iv_good.max(), 60.0 / iv_good.min())
)
print("BPM from autocorrelation: %.0f  (cross-check)" % res.bpm_autocorr)
for w in res.warnings:
    print("WARNING:", w)

pc.to_dataframe(res).to_csv("pulse_processed.csv", index=False)

fig = pc.make_figure(res, plt.figure(figsize=(11, 9)))
fig.savefig("pulse_processed.png", dpi=150)
print("Saved pulse_processed.png and pulse_processed.csv")
plt.show()
