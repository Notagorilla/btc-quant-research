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

from .config import DERIVED_DIR, RESULTS_DIR, STALE_MS
from .data import load_grid

# Robustness (DECISIONS D8): in busy hours the collector falls behind on the heavy perp
# stream and stamps ts_local late, which by itself can make perp look like it lags.
# Re-run the cross-correlation on hours where perp receive latency stayed low.
CLEAN_P99_MS = 100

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
    dq = pd.read_parquet(DERIVED_DIR / "dq_hourly.parquet")
    p = dq[(dq.venue == "perp") & (dq.kind == "bbo")]
    clean_hours = set(p.loc[p.lat_p99_ms < CLEAN_P99_MS, "hour"])
    in_clean = r.time.dt.floor("h").isin(clean_hours)
    clean = xcorr(r.where(in_clean))          # NaN outside clean hours -> pairs dropped
    print(f"clean hours (perp bbo p99 latency < {CLEAN_P99_MS} ms): "
          f"{r.time[in_clean].dt.floor('h').nunique()} pre-holdout hours")
    table = pd.DataFrame({"all": overall, f"clean_p99<{CLEAN_P99_MS}ms": clean, **by_day})
    table.index.name = "lag_ms_spot_after_perp"
    table.to_csv(RESULTS_DIR / "leadlag_xcorr.csv")

    # share of 100 ms intervals where each venue's mid moved at all
    moved = (r[["spot", "perp"]].fillna(0) != 0).mean().to_dict()
    for name, xc in (("all hours", overall), ("clean hours", clean)):
        asym = xc[100] - xc[-100]
        print(f"{name}: corr at 0 = {xc[0]:.3f}; +100 ms (perp first) = {xc[100]:.3f}; "
              f"-100 ms (spot first) = {xc[-100]:.3f}; asymmetry = {asym:+.3f}")
    print(f"share of 100 ms steps with a mid change: {moved}")

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(overall.index, overall.values, width=80, label="all pre-holdout hours")
    ax.plot(clean.index, clean.values, "k--", lw=1.5, label=f"hours with perp p99 latency < {CLEAN_P99_MS} ms")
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
