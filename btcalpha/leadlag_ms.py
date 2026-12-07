"""R4: spot–perp lead-lag at 1 ms resolution, on raw ticks (DECISIONS R4).

Three series:
  local     last spot / perp mid *received* at or before each 1 ms grid point (ts_local).
            What a trader on my box sees; includes my collector's receive latency (D8).
  exchange  last spot / perp *trade price* at or before each 1 ms grid point, indexed by
            Binance's trade time T. Removes my receive latency; ms resolution.
  local_trades  the same trades indexed by ts_local (control added after review, E1).
                What my receive path does to this curve is measured in latency_t.py (E2).

For each hour: 1 ms log returns of both venues, cross-correlation
corr(r_spot(t + k), r_perp(t)) for |k| <= MAX_LAG_MS via FFT, and the asymmetry
A = sum_{k=1..50} corr_k - sum_{k=-50..-1} corr_k (> 0 = perp first). Hours are the
unit of uncertainty. Descriptive only.

Usage:  python -m btcalpha.leadlag_ms              pre-holdout hours
        python -m btcalpha.leadlag_ms --holdout    holdout hours, ONCE (pre-declared in
                                                   DECISIONS R4; refuses to run twice)
"""
from __future__ import annotations

import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .build_grid import last_index_at_or_before, read_partition, sample, to_numpy
from .config import CUTOFF, DERIVED_DIR, HOLDOUT_START, RESULTS_DIR, START, STALE_MS, to_us

MS = 1000                 # microseconds per millisecond
MAX_LAG_MS = 500
ASYM_MS = 50              # window for the asymmetry statistic, fixed in R4
TRADE_STALE_MS = 10_000   # trades are sparse: only a >10 s silence counts as a gap
HEAD_US = 10 * 1_000_000  # rows before the hour needed to know the price at its start
CLEAN_P99_MS = 100        # same threshold as D8
VENUES = {"spot": "binance_spot", "perp": "binance_um"}
CLOCKS = ("local", "exchange", "local_trades")


# ---------------------------------------------------------------- pure helpers
def xcorr_fft(x: np.ndarray, y: np.ndarray, max_lag: int) -> np.ndarray:
    """c[j] = sum_t y[t + k] * x[t] for k = j - max_lag, k in [-max_lag, max_lag].

    Zero-padded FFT, so there is no circular wrap-around for |k| <= max_lag.
    """
    n = len(x)
    nfft = 1 << int(np.ceil(np.log2(n + max_lag + 1)))
    c = np.fft.irfft(np.fft.rfft(y, nfft) * np.conj(np.fft.rfft(x, nfft)), nfft)
    return np.concatenate([c[nfft - max_lag:], c[:max_lag + 1]])


def asymmetry(corr: np.ndarray, max_lag: int, w: int = ASYM_MS) -> float:
    """sum of corr over k = 1..w minus k = -w..-1 (corr indexed k = -max_lag..max_lag)."""
    mid = max_lag
    return float(corr[mid + 1: mid + w + 1].sum() - corr[mid - w: mid].sum())


def grid_returns(ts: np.ndarray, px: np.ndarray, grid: np.ndarray, stale_ms: float) -> np.ndarray:
    """1 ms log returns (bp) of the last price at or before each grid point.

    Information boundary as in build_grid: only rows with ts <= grid time count. Returns
    touching a stale price (older than stale_ms) or no price yet are 0 (no information).
    """
    i = last_index_at_or_before(ts, grid)
    p = sample(px, i)
    age_ms = (grid - sample(ts.astype(float), i)) / MS
    p[age_ms > stale_ms] = np.nan
    r = 1e4 * np.diff(np.log(p))
    return np.nan_to_num(r, nan=0.0)


def rows_in(a: dict, b: dict, key: str, lo: int, hi: int) -> dict:
    """Rows of partitions a and b with lo <= row[key] < hi, stable-sorted by key."""
    out = {k: np.concatenate([a[k], b[k]]) for k in a}
    keep = (out[key] >= lo) & (out[key] < hi)
    out = {k: v[keep] for k, v in out.items()}
    order = np.argsort(out[key], kind="stable")
    return {k: v[order] for k, v in out.items()}


# ---------------------------------------------------------------- per hour
BBO = ["ts_local", "bid_px", "ask_px"]
TRD = ["ts_local", "ts_trade", "price"]


def hour_series(prev: dict, cur: dict, lo: int, hi: int):
    """Return {clock: {venue: 1 ms returns}} and the hour's spot realised vol (bp)."""
    grid = np.arange(lo, hi + MS, MS, dtype=np.int64)      # n+1 points -> n returns
    out = {"local": {}, "exchange": {}, "local_trades": {}}
    for v in VENUES:
        b = rows_in(prev[v]["bbo"], cur[v]["bbo"], "ts_local", lo - HEAD_US, hi)
        out["local"][v] = grid_returns(b["ts_local"], (b["bid_px"] + b["ask_px"]) / 2, grid, STALE_MS)
        t = rows_in(prev[v]["trade"], cur[v]["trade"], "ts_trade", lo - HEAD_US, hi)
        out["exchange"][v] = grid_returns(t["ts_trade"], t["price"], grid, TRADE_STALE_MS)
        # control added after review: the SAME trades on my receive clock. local vs
        # local_trades isolates quotes vs trades; local_trades vs exchange isolates the clock.
        tl = rows_in(prev[v]["trade"], cur[v]["trade"], "ts_local", lo - HEAD_US, hi)
        out["local_trades"][v] = grid_returns(tl["ts_local"], tl["price"], grid, TRADE_STALE_MS)
    r1s = out["local"]["spot"][: len(grid) // 1000 * 1000 - 1000].reshape(-1, 1000).sum(axis=1)
    return out, float(np.sqrt(np.sum(r1s ** 2)))


def load(v: str, hour: pd.Timestamp) -> dict:
    return {"bbo": to_numpy(read_partition(VENUES[v], "bbo", hour, BBO), BBO),
            "trade": to_numpy(read_partition(VENUES[v], "trade", hour, TRD), TRD)}


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    holdout = "--holdout" in sys.argv
    if holdout:
        # second, pre-declared look at the holdout period (DECISIONS R4); once only
        begin, end, tag = HOLDOUT_START, CUTOFF, "_holdout"
        if (RESULTS_DIR / f"leadlag_ms{tag}_summary.csv").exists():
            sys.exit("R4 holdout check has already been run once.")
    else:
        begin, end, tag = START, HOLDOUT_START, ""          # never read past HOLDOUT_START
    hours = pd.date_range(begin.floor("h"), end.ceil("h") - pd.Timedelta(hours=1), freq="h")
    lags = np.arange(-MAX_LAG_MS, MAX_LAG_MS + 1)
    pooled = {c: {"num": np.zeros(len(lags)), "sxx": 0.0, "syy": 0.0} for c in CLOCKS}
    rows, curves = [], []
    prev = {v: load(v, hours[0] - pd.Timedelta(hours=1)) for v in VENUES}
    t0 = time.time()
    for h in hours:
        lo, hi = max(to_us(h), to_us(begin)), min(to_us(h + pd.Timedelta(hours=1)), to_us(end))
        cur = {v: load(v, h) for v in VENUES}
        series, rv = hour_series(prev, cur, lo, hi)
        prev = cur
        for clock, s in series.items():
            x, y = s["perp"], s["spot"]
            num = xcorr_fft(x, y, MAX_LAG_MS)
            sxx, syy = float(x @ x), float(y @ y)
            if sxx == 0 or syy == 0:
                continue
            corr = num / np.sqrt(sxx * syy)
            P = pooled[clock]
            P["num"] += num
            P["sxx"] += sxx
            P["syy"] += syy
            rows.append({"hour": h, "clock": clock, "asym": asymmetry(corr, MAX_LAG_MS),
                         "peak_lag_ms": int(lags[np.argmax(corr)]), "corr_0": corr[MAX_LAG_MS],
                         "spot_rv_bp": rv, "spot_moves": int((y != 0).sum()),
                         "perp_moves": int((x != 0).sum())})
            curves.append(pd.Series(corr, index=lags, name=(h, clock)))
        print(f"{h:%m-%d %H}:00 done ({time.time() - t0:.0f}s)", flush=True)

    hourly = pd.DataFrame(rows)
    dq = pd.read_parquet(DERIVED_DIR / "dq_hourly.parquet")
    p99 = dq[(dq.venue == "perp") & (dq.kind == "bbo")].set_index("hour")["lat_p99_ms"]
    hourly["clean"] = hourly["hour"].map(p99) < CLEAN_P99_MS
    # volatility terciles over the pre-holdout hours (same cut for both clocks). Not used
    # on the holdout: too few hours, mostly one regime (R4).
    rv_h = hourly.drop_duplicates("hour").set_index("hour")["spot_rv_bp"]
    with_vol = not holdout and rv_h.nunique() >= 3     # e.g. the 1-hour sample has too few
    if with_vol:
        terc = pd.qcut(rv_h, 3, labels=["low", "mid", "high"])
        hourly["vol_tercile"] = hourly["hour"].map(terc)
    hourly.to_csv(RESULTS_DIR / f"leadlag_ms{tag}_hourly.csv", index=False)

    pooled_corr = pd.DataFrame({c: P["num"] / np.sqrt(P["sxx"] * P["syy"]) for c, P in pooled.items()},
                               index=pd.Index(lags, name="lag_ms_spot_after_perp"))
    pooled_corr.to_csv(RESULTS_DIR / f"leadlag_ms{tag}_pooled.csv")

    summ = summarise(hourly, pooled_corr, with_vol=with_vol)
    summ.to_csv(RESULTS_DIR / f"leadlag_ms{tag}_summary.csv", index=False)
    plot(pooled_corr, hourly, tag, with_vol)
    print(summ.to_string(index=False))


def summarise(hourly: pd.DataFrame, pooled_corr: pd.DataFrame, with_vol: bool = True) -> pd.DataFrame:
    out = []
    vol = [(f"vol_{t}", lambda d, t=t: d[d.vol_tercile == t]) for t in ("low", "mid", "high")]
    groups = [("all", lambda d: d)] + (vol if with_vol else []) + \
             [("clean", lambda d: d[d.clean]), ("busy", lambda d: d[~d.clean])]
    for clock in CLOCKS:
        d0 = hourly[hourly.clock == clock]
        for name, f in groups:
            d = f(d0)
            a = d["asym"]
            out.append({"clock": clock, "group": name, "n_hours": len(d),
                        "asym_mean": a.mean(), "asym_se": a.std(ddof=1) / np.sqrt(len(a)),
                        "hours_asym_positive": f"{(a > 0).sum()}/{len(a)}",
                        "median_hour_peak_ms": d["peak_lag_ms"].median()})
        pc = pooled_corr[clock]
        out.append({"clock": clock, "group": "POOLED", "n_hours": len(d0),
                    "asym_mean": asymmetry(pc.to_numpy(), MAX_LAG_MS), "asym_se": np.nan,
                    "hours_asym_positive": "", "median_hour_peak_ms": int(pc.idxmax())})
    return pd.DataFrame(out)


def plot(pooled_corr: pd.DataFrame, hourly: pd.DataFrame, tag: str = "", with_vol: bool = True):
    period = "holdout period" if tag else "pre-holdout"
    fig, axes = plt.subplots(1, 3 if with_vol else 2, figsize=(18 if with_vol else 12, 4.6))
    for ax, clock, title in ((axes[0], "local", "local receive clock, mid quotes"),
                             (axes[1], "exchange", "exchange clock (trade time T), trades")):
        c = pooled_corr[clock].loc[-100:100]
        ax.bar(c.index, c.values, width=0.9, label=f"{clock} clock")
        if clock == "exchange" and "local_trades" in pooled_corr:
            lt = pooled_corr["local_trades"].loc[-100:100]
            ax.plot(lt.index, lt.values, color="C3", lw=1.2, label="same trades, local receive clock")
            ax.legend(fontsize=8)
        ax.axvline(0, color="k", lw=0.8)
        ax.set(title=f"{title}\n1 ms cross-correlation, {period}", ylabel="correlation of 1 ms returns",
               xlabel="lag k (ms): spot return k after perp return (k > 0 = perp leads)")
    if not with_vol:
        fig.tight_layout()
        fig.savefig(RESULTS_DIR / f"leadlag_ms{tag}.png", dpi=130)
        return
    ax = axes[2]
    groups = ["low", "mid", "high"]
    for j, clock in enumerate(("local", "exchange")):
        d = hourly[hourly.clock == clock].groupby("vol_tercile", observed=True)["asym"]
        m, se = d.mean().reindex(groups), (d.std(ddof=1) / np.sqrt(d.count())).reindex(groups)
        ax.errorbar(np.arange(3) + (j - 0.5) * 0.15, m, yerr=se, fmt="o", capsize=3, label=clock)
    ax.axhline(0, color="k", lw=0.8)
    ax.set_xticks(range(3), [f"{g} vol" for g in groups])
    ax.set(title=f"Lead asymmetry (±{ASYM_MS} ms) by volatility\ntercile of the hour, pre-holdout",
           ylabel="Σcorr(perp first) − Σcorr(spot first), mean ± s.e. over hours")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "leadlag_ms.png", dpi=130)


if __name__ == "__main__":
    main()
