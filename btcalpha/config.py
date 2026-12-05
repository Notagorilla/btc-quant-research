"""Single source of truth for paths, the research window and the holdout split."""
import os
from pathlib import Path

import pandas as pd

# RAVEN_ROOT / RAVEN_START / RAVEN_CUTOFF exist only so tests can run the pipeline on
# synthetic data; normal runs use the defaults below.
ROOT = Path(os.environ.get("RAVEN_ROOT", Path(__file__).resolve().parent.parent))
RAW_DIR = ROOT / "data"          # collector output (not in git)
DERIVED_DIR = ROOT / "derived"   # grids built from raw (not in git)
RESULTS_DIR = ROOT / "results"   # tables and figures (in git)

# Research window (DECISIONS D7). START = systemd start of the collector; the 2-minute
# manual test run before it is excluded. Data after CUTOFF is not used at all.
START = pd.Timestamp(os.environ.get("RAVEN_START", "2026-11-30 14:14:18"), tz="UTC")
CUTOFF = pd.Timestamp(os.environ.get("RAVEN_CUTOFF", "2026-12-04 14:54:00"), tz="UTC")

# Holdout = last 20% of the window by time. Nothing in exploration / CV may load rows at
# or after HOLDOUT_START; btcalpha.data.load_grid enforces it.
HOLDOUT_FRAC = 0.20
HOLDOUT_START = (START + (CUTOFF - START) * (1 - HOLDOUT_FRAC)).ceil("s")

HORIZONS = (5, 30)                              # seconds
DELAYS_MS = (0, 10, 50, 100, 250, 500, 1000)    # feature delays for the latency study
STALE_MS = 2000      # a spot quote older than this at a grid point = inside a data gap

# directional-accuracy thresholds |y| > theta, in bp
THETAS = {5: (0.5, 1.0, 2.0), 30: (1.0, 2.0, 5.0)}


def to_us(ts: pd.Timestamp) -> int:
    return int(ts.value // 1000)
