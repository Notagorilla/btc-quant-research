"""Model-free lead-lag: cross-correlation of 100 ms spot and perp mid returns.

corr(r_spot(t + k), r_perp(t)) for k in -2 s .. +2 s. A peak at k > 0 means perp moves
first and spot follows k later. Pre-holdout data only, reported overall and per day.

Usage:  python -m btcalpha.leadlag
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import RESULTS_DIR, STALE_MS
from .data import load_grid

MAX_LAG = 20   # steps of 100 ms


def returns_100ms(g: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({"time": g["time"]})
    for v in ("spot", "perp"):
        m = g[f"{v}_mid"].where(g[f"{v}_age_ms"] <= STALE_MS)
        out[v] = 1e4 * np.log(m).diff()
    return out


def xcorr(r: pd.DataFrame, max_lag: int = MAX_LAG) -> pd.Series:
    vals = {}
    for k in range(-max_lag, max_lag + 1):
        vals[k * 100] = r["spot"].shift(-k).corr(r["perp"])   # spot k steps after perp
    return pd.Series(vals, name="corr")


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    r = returns_100ms(load_grid("pre", "grid_100ms.parquet"))
    overall = xcorr(r)
    by_day = {str(d): xcorr(x) for d, x in r.groupby(r.time.dt.date) if len(x) > 36000}
    table = pd.DataFrame({"all": overall, **by_day})
    table.index.name = "lag_ms_spot_after_perp"
    table.to_csv(RESULTS_DIR / "leadlag_xcorr.csv")

    # share of 100 ms intervals where each venue's mid moved at all
    moved = (r[["spot", "perp"]].fillna(0) != 0).mean().to_dict()
    peak = int(overall.drop(0).idxmax())
    print(f"peak (excluding 0): {peak} ms, corr {overall[peak]:.3f}; at 0: {overall[0]:.3f}")
    print(f"share of 100 ms steps with a mid change: {moved}")

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(overall.index, overall.values, width=80, label="all pre-holdout days")
    for d, s in by_day.items():
        ax.plot(s.index, s.values, lw=1, alpha=0.7, label=d)
    ax.axhline(0, color="k", lw=0.8)
    ax.set(xlabel="lag k (ms): spot return k after perp return (k > 0 = perp leads)",
           ylabel="correlation of 100 ms mid returns",
           title="Spot–perp cross-correlation")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "leadlag_xcorr.png", dpi=130)


if __name__ == "__main__":
    main()
