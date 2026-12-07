"""Data-quality report: volume, uptime, gaps, message rates, anomalies.

Inputs: logs/events.jsonl, logs/stats.jsonl (collector), derived/dq_hourly.parquet
(counts and latencies only, whole window) and the pre-holdout 1 s grid (gap and
zero-label statistics; prices of the holdout are not looked at).

Usage:  python -m btcalpha.dq     -> results/data_quality.md + figures
"""
from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import CUTOFF, DERIVED_DIR, RAW_DIR, RESULTS_DIR, ROOT, STALE_MS, START, to_us
from .build_grid import read_partition
from .data import load_grid
from .features import targets


def md(df: pd.DataFrame) -> str:
    """Minimal markdown table (avoids a tabulate dependency)."""
    df = df.reset_index()
    rows = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * df.shape[1]]
    rows += ["| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)]
    return "\n".join(rows)

LOG_DIR = ROOT / "logs"


STREAMS = {"spot bbo": ("binance_spot", "bbo"), "spot trade": ("binance_spot", "trade"),
           "perp bbo": ("binance_um", "bbo"), "perp trade": ("binance_um", "trade")}
SEAM_WINDOW_S = 120


def stream_silence(t: pd.Timestamp, window_s: int = SEAM_WINDOW_S) -> dict:
    """Longest gap (s) between consecutive rows *on disk* per stream, within +-window_s
    of t. Measured on the Parquet files, so it covers a quiet stream and a failed write
    alike. Uses ts_local only (no prices)."""
    lo, hi = to_us(t) - window_s * 1_000_000, to_us(t) + window_s * 1_000_000
    out = {}
    for name, (venue, kind) in STREAMS.items():
        ts = []
        for h in {(t - pd.Timedelta(seconds=window_s)).floor("h") - pd.Timedelta(hours=1),
                  (t - pd.Timedelta(seconds=window_s)).floor("h"),
                  (t + pd.Timedelta(seconds=window_s)).floor("h")}:
            tbl = read_partition(venue, kind, h, ["ts_local"])
            if tbl is not None:
                ts.append(tbl.column("ts_local").to_numpy())
        x = np.sort(np.concatenate(ts)) if ts else np.array([])
        x = x[(x >= lo) & (x < hi)]
        out[name] = float(np.diff(x).max() / 1e6) if len(x) > 1 else np.nan
    return out


def read_jsonl(path):
    if not path.exists():
        return pd.DataFrame()
    return pd.DataFrame([json.loads(l) for l in open(path) if l.strip()])


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    lines = ["# Data-quality report", ""]
    win_h = (CUTOFF - START).total_seconds() / 3600
    lines += [f"Research window: {START} → {CUTOFF} ({win_h:.1f} h).", ""]

    # ---- volume on disk
    raw_bytes = sum(p.stat().st_size for p in RAW_DIR.rglob("*.parquet"))
    lines += [f"Raw Parquet on disk: {raw_bytes / 1e9:.2f} GB "
              f"(includes capture after the cutoff).", ""]

    # ---- process events: restarts and reconnects
    ev = read_jsonl(LOG_DIR / "events.jsonl")
    if len(ev):
        ev["time"] = pd.to_datetime(ev["ts_local"], unit="us", utc=True)
        ev = ev[(ev.time >= START) & (ev.time < CUTOFF)]
        counts = ev["event"].value_counts().to_dict()
        lines += ["## Process events inside the window", "", f"Counts: {counts}", ""]
        seams = []
        stops = ev[ev.event == "stop"]
        for _, s in stops.iterrows():
            nxt = ev[(ev.event == "start") & (ev.time > s.time)]
            if len(nxt):
                seams.append({"time": s.time, "event": "restart", "conn": "all",
                              "process_gap_s": (nxt.iloc[0].time - s.time).total_seconds()})
        for etype in ("disconnect", "stale"):
            for _, r in ev[ev.event == etype].iterrows():
                seams.append({"time": r.time, "event": etype, "conn": r.get("conn", ""),
                              "process_gap_s": 0.0})
        if seams:
            tab = pd.DataFrame(sorted(seams, key=lambda d: d["time"]))
            sil = pd.DataFrame([stream_silence(t) for t in tab.time])
            tab = pd.concat([tab, sil.add_prefix("silence_s ")], axis=1)
            tab["time"] = tab.time.dt.strftime("%Y-%m-%d %H:%M:%S")
            total_gap = tab.process_gap_s.sum()
            lines += [f"Process gaps and the longest silence of each stream within ±{SEAM_WINDOW_S} s, "
                      "measured on the Parquet files on disk (so a quiet stream and a failed "
                      "write both show up). A disconnect stops one connection, not the process.", "",
                      md(tab.set_index("time").round(1)), "",
                      f"Process downtime from restarts: {total_gap:.1f} s "
                      f"→ process uptime {100 * (1 - total_gap / (win_h * 3600)):.4f} %. "
                      "Stream silences around these events are longer: they include "
                      "reconnecting and waiting for the first message.", ""]

    # ---- message rates per minute
    st = read_jsonl(LOG_DIR / "stats.jsonl")
    if len(st):
        st["time"] = pd.to_datetime(st["ts_local"], unit="us", utc=True)
        st = st[(st.time >= START) & (st.time < CUTOFF)]
        rates = pd.DataFrame(st["counts"].tolist(), index=st.time) / st["window_s"].values[:, None]
        zero_minutes = int((rates == 0).any(axis=1).sum())
        desc = rates.describe(percentiles=[0.05, 0.5, 0.95]).T[["mean", "5%", "50%", "95%", "max"]]
        lines += ["## Message rates (msg/s, per-minute windows)", "",
                  md(desc.round(1)), "",
                  f"Minutes in which any stream delivered 0 messages: {zero_minutes}.", ""]
        hourly = rates.resample("1h").mean()
        ax = hourly.plot(figsize=(10, 4), logy=True)
        ax.set(xlabel="time (UTC)", ylabel="messages per second (hourly mean, log scale)",
               title="Message rate by stream")
        plt.tight_layout()
        plt.savefig(RESULTS_DIR / "dq_message_rates.png", dpi=130)
        plt.close()
        by_hour = rates.groupby(rates.index.hour).mean()
        extremes = by_hour.loc[[by_hour.iloc[:, 0].idxmax(), by_hour.iloc[:, 0].idxmin()]]
        extremes.index.name = "utc_hour"
        lines += ["Mean msg/s by UTC hour of day (busiest and quietest):", "",
                  md(extremes.round(0)), ""]

    # ---- per-hour anomalies and latency
    dq = pd.read_parquet(DERIVED_DIR / "dq_hourly.parquet")
    agg = dq.groupby(["venue", "kind"]).agg(
        msgs=("n_msgs", "sum"),
        crossed=("n_crossed", "sum"), zero_spread=("n_zero_spread", "sum"),
        dup_ids=("n_dup_id", "sum"), ids_backwards=("n_id_backwards", "sum"),
        max_silence_s=("max_silence_s", "max"),
        lat_p50_ms_median_hour=("lat_p50_ms", "median"),
        lat_p99_ms_worst_hour=("lat_p99_ms", "max"),
        neg_latency_frac_mean=("lat_neg_frac", "mean"))
    lines += ["## Anomalies and latency (ts_local − ts_exchange)", "",
              md(agg.round(3)), "",
              "Spot bookTicker has no exchange timestamp, so no latency can be measured "
              "for it; ordering there relies on update_id and ts_local.", ""]

    # ---- grid gaps and zero labels (pre-holdout only)
    g = load_grid("pre")
    stale = g["spot_age_ms_d0"] > STALE_MS
    lines += ["## 1-second grid (pre-holdout)", "",
              f"Grid points: {len(g):,}; spot quote stale > {STALE_MS} ms (dropped): "
              f"{int(stale.sum()):,} ({100 * stale.mean():.3f} %).", ""]
    Y = targets(g)
    Y["date"] = g["time"].dt.date
    zl = Y.groupby("date").agg(
        zero_5s=("y5", lambda s: (s == 0).mean()), zero_30s=("y30", lambda s: (s == 0).mean()),
        std_5s_bp=("y5", "std"), std_30s_bp=("y30", "std"))
    lines += ["Share of labels exactly zero, and label std, by day:", "",
              md(zl.round(3)), ""]

    (RESULTS_DIR / "data_quality.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
