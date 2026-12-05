"""Cut a small sample of raw collector data so the pipeline can be run without the full
7 GB capture (brief §6: "sample data, MB not GB").

Copies one hour of all four raw streams, plus the previous partition's last file (a raw
file is filed under the hour of its first row, so it can hold rows of the next hour), and
the collector log lines from that hour, into sample/ with the same layout as the repo.

The default hour, 1 Dec 23:00 UTC, is pre-holdout, quiet (small files) and "clean" in the
D8 sense (perp receive latency p99 < 100 ms), so every analysis produces output on it.
Run the pipeline on it with:

    RAVEN_ROOT=sample RAVEN_START="2026-12-01 23:00:00" RAVEN_CUTOFF="2026-12-02 00:00:00" \\
        python -m btcalpha.build_grid   # then dq, run_cv, zeros, schemes, leadlag

Usage:  python -m btcalpha.make_sample [--hour "2026-12-01 23:00"]
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import pandas as pd

from .config import HOLDOUT_START, ROOT, to_us

STREAMS = [("binance_spot", "bbo"), ("binance_spot", "trade"),
           ("binance_um", "bbo"), ("binance_um", "trade")]


def partition(venue: str, kind: str, hour: pd.Timestamp, root: Path = ROOT) -> Path:
    return root / "data" / venue / kind / f"{hour:%Y-%m-%d}" / f"{hour:%H}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hour", default="2026-12-01 23:00")
    ap.add_argument("--out", default=str(ROOT / "sample"))
    a = ap.parse_args()
    hour = pd.Timestamp(a.hour, tz="UTC").floor("h")
    if hour + pd.Timedelta(hours=1) > HOLDOUT_START:
        raise SystemExit("refusing to copy holdout data into the sample")
    out = Path(a.out)

    total = 0
    for venue, kind in STREAMS:
        prev = sorted(partition(venue, kind, hour - pd.Timedelta(hours=1)).glob("*.parquet"))[-1:]
        own = sorted(partition(venue, kind, hour).glob("*.parquet"))
        for f in prev + own:
            dst = partition(venue, kind, pd.Timestamp(f"{f.parent.parent.name} {f.parent.name}:00"), out) / f.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            total += f.stat().st_size

    lo, hi = to_us(hour), to_us(hour + pd.Timedelta(hours=1))
    (out / "logs").mkdir(parents=True, exist_ok=True)
    for name in ("events.jsonl", "stats.jsonl"):
        lines = [ln for ln in (ROOT / "logs" / name).read_text().splitlines()
                 if ln.strip() and lo <= json.loads(ln)["ts_local"] < hi]
        (out / "logs" / name).write_text("".join(ln + "\n" for ln in lines))
    print(f"sample for {hour} -> {out}: {total / 1e6:.1f} MB of raw Parquet")


if __name__ == "__main__":
    main()
