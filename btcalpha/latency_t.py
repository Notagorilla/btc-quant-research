"""E1 follow-up (post-hoc, pre-holdout only): how much of the R4 trade lead could my
receive path add?

R4 found the perp-trade lead on two clocks: Binance's trade time T and my receive time.
The local-clock lag between a perp and a spot trade is the T lag plus the difference of
their receive delays d = ts_local - T. So the receive path biases the local curve by
d_spot - d_perp, and only for the trades that drive the peak. This measures that
directly, per trade, instead of from stream-level medians of ts_local - E:

  1. d = ts_local - T for every trade, and for price-changing trades only (the trades
     that make a nonzero 1 ms return);
  2. matched pairs: each spot price-change trade with the nearest perp price-change
     trade within +-10 ms on T. shift = d_spot - d_perp is how far my clock moves that
     pair's lag (> 0 makes the perp look earlier);
  3. the return-weighted delay, which is what a cross-correlation of returns sees: per
     hour and venue, the 1 ms returns of the same trades on T and on ts_local are
     cross-correlated, and the delay is the median lag of the positive correlation mass
     in -200..200 ms. delay_spot - delay_perp is how far my clock shifts R4's curve
     (> 0 inflates the perp lead);
  4. how many trades fall in a different clock hour on T than on ts_local (R4 cuts hour
     windows on each clock separately).

Usage:  python -m btcalpha.latency_t
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .build_grid import read_partition, to_numpy
from .config import DERIVED_DIR, HOLDOUT_START, RESULTS_DIR, START, to_us
from .leadlag_ms import CLEAN_P99_MS, HEAD_US, TRADE_STALE_MS, VENUES, grid_returns, xcorr_fft

COLS = ["ts_local", "ts_trade", "price"]
PAIR_US = 10_000       # pairing window on T, +-10 ms
H_US = 3_600_000_000
DELAY_LAG_MS = 200


def price_changes(price: np.ndarray) -> np.ndarray:
    """True where a trade's price differs from the previous trade's (first row: False)."""
    m = np.zeros(len(price), dtype=bool)
    m[1:] = price[1:] != price[:-1]
    return m


def nearest_pairs(t_spot: np.ndarray, t_perp: np.ndarray, window: int):
    """For each spot time, index of the nearest perp time (both sorted), or -1 if none
    within the window."""
    j = np.searchsorted(t_perp, t_spot)
    lo, hi = np.clip(j - 1, 0, len(t_perp) - 1), np.clip(j, 0, len(t_perp) - 1)
    pick = np.where(np.abs(t_perp[lo] - t_spot) <= np.abs(t_perp[hi] - t_spot), lo, hi)
    ok = np.abs(t_perp[pick] - t_spot) <= window
    return np.where(ok, pick, -1)


def mass_median_lag(corr: np.ndarray, max_lag: int) -> float:
    """Median lag of the positive part of a cross-correlation (corr indexed -max_lag..max_lag)."""
    pos = np.clip(corr, 0, None)
    return float(np.arange(-max_lag, max_lag + 1)[np.searchsorted(np.cumsum(pos) / pos.sum(), 0.5)])


def return_weighted_delay(df: pd.DataFrame, lo: int, hi: int):
    """Cross-correlation numerator and normaliser of the same trades' 1 ms returns on
    ts_local (shifted by k) against T, for one hour."""
    grid = np.arange(lo, hi + 1000, 1000, dtype=np.int64)
    r = {}
    for clock in ("ts_trade", "ts_local"):
        d = df[(df[clock] >= lo - HEAD_US) & (df[clock] < hi)].sort_values(clock, kind="stable")
        r[clock] = grid_returns(d[clock].to_numpy(), d.price.to_numpy(), grid, TRADE_STALE_MS)
    a, b = r["ts_trade"], r["ts_local"]
    num = xcorr_fft(a, b, DELAY_LAG_MS)                  # sum_t b[t + k] a[t]
    return num, float(np.sqrt((a @ a) * (b @ b)))


def load_trades(v: str, hours) -> pd.DataFrame:
    parts = []
    for h in hours:
        d = to_numpy(read_partition(VENUES[v], "trade", h, COLS), COLS)
        if len(d["ts_local"]):
            parts.append(pd.DataFrame(d))
    df = pd.concat(parts, ignore_index=True).sort_values("ts_trade", kind="stable")
    df = df[(df.ts_trade >= to_us(START)) & (df.ts_trade < to_us(HOLDOUT_START))]
    df = df.reset_index(drop=True)
    df["d_ms"] = (df.ts_local - df.ts_trade) / 1000.0
    df["chg"] = price_changes(df.price.to_numpy())
    df["hour"] = pd.to_datetime(df.ts_trade // H_US * H_US, unit="us", utc=True)
    return df


def q(x) -> dict:
    x = np.asarray(x, dtype=float)
    if len(x) == 0:                      # e.g. no busy hours in the 1-hour sample
        return {"n": 0}
    return {"n": len(x), "mean": x.mean(), "p10": np.percentile(x, 10),
            "p50": np.median(x), "p90": np.percentile(x, 90)}


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    hours = pd.date_range(START.floor("h"), HOLDOUT_START.ceil("h") - pd.Timedelta(hours=1), freq="h")
    T = {v: load_trades(v, hours) for v in VENUES}
    dq = pd.read_parquet(DERIVED_DIR / "dq_hourly.parquet")
    p99 = dq[(dq.venue == "perp") & (dq.kind == "bbo")].set_index("hour")["lat_p99_ms"]

    rows = []
    for v, df in T.items():
        rows.append({"what": f"d = ts_local - T, {v}, all trades", **q(df.d_ms)})
        rows.append({"what": f"d = ts_local - T, {v}, price-change trades", **q(df.d_ms[df.chg])})

    s, p = T["spot"][T["spot"].chg], T["perp"][T["perp"].chg]
    k = nearest_pairs(s.ts_trade.to_numpy(), p.ts_trade.to_numpy(), PAIR_US)
    ok = k >= 0
    s_ok, p_ok = s[ok], p.iloc[k[ok]]
    pairs = pd.DataFrame({"hour": s_ok.hour.to_numpy(),
                          "lag_T_ms": (s_ok.ts_trade.to_numpy() - p_ok.ts_trade.to_numpy()) / 1000,
                          "shift_ms": s_ok.d_ms.to_numpy() - p_ok.d_ms.to_numpy()})
    pairs["clean"] = pairs.hour.map(p99) < CLEAN_P99_MS
    lead = pairs.lag_T_ms.between(0, 5, inclusive="right")   # the R4 peak region, perp first
    for name, m in (("all pairs", slice(None)), ("perp-first pairs, 0 < lag_T <= 5 ms", lead),
                    ("pairs, clean hours", pairs.clean), ("pairs, busy hours", ~pairs.clean)):
        rows.append({"what": f"shift = d_spot - d_perp, {name}", **q(pairs.shift_ms[m])})
    per_hour = pairs.groupby("hour").shift_ms.median()
    rows.append({"what": "shift, per-hour medians", **q(per_hour)})

    # return-weighted delay, per hour and pooled
    drows, pooled = [], {v: [0.0, 0.0] for v in VENUES}
    for h in hours:
        lo, hi = max(to_us(h), to_us(START)), min(to_us(h + pd.Timedelta(hours=1)), to_us(HOLDOUT_START))
        rec, res = {"hour": h}, {v: return_weighted_delay(df, lo, hi) for v, df in T.items()}
        if any(den == 0 for _, den in res.values()):
            continue
        for v, (num, den) in res.items():
            rec[f"delay_{v}_ms"] = mass_median_lag(num / den, DELAY_LAG_MS)
            rec[f"peak_{v}_ms"] = int(np.argmax(num)) - DELAY_LAG_MS
            pooled[v][0] = pooled[v][0] + num
            pooled[v][1] += den
        drows.append(rec)
    dh = pd.DataFrame(drows)
    dh["shift_ms"] = dh.delay_spot_ms - dh.delay_perp_ms
    dh["clean"] = dh.hour.map(p99) < CLEAN_P99_MS
    dh.to_csv(RESULTS_DIR / "latency_t_hourly.csv", index=False)
    for v in VENUES:
        rows.append({"what": f"return-weighted delay, {v}, per hour", **q(dh[f"delay_{v}_ms"])})
        rows.append({"what": f"return-weighted delay, {v}, pooled",
                     "p50": mass_median_lag(pooled[v][0] / pooled[v][1], DELAY_LAG_MS)})
    for name, m in (("all hours", slice(None)), ("clean hours", dh.clean), ("busy hours", ~dh.clean)):
        rows.append({"what": f"return-weighted shift = delay_spot - delay_perp, {name}", **q(dh.shift_ms[m])})

    for v, df in T.items():
        loc_h = df.ts_local // H_US
        n_cross = int((loc_h != df.ts_trade // H_US).sum())
        rows.append({"what": f"{v} trades in a different hour on T and ts_local", "n": n_cross,
                     "mean": n_cross / len(df)})

    out = pd.DataFrame(rows)
    out.to_csv(RESULTS_DIR / "latency_t.csv", index=False)
    pd.set_option("display.width", 200)
    print(out.to_string(index=False, float_format=lambda x: f"{x:.4g}"))
    print(f"\npaired: {ok.sum()} of {len(s)} spot price-change trades "
          f"({ok.mean():.1%}); hours with median shift > 0: {(per_hour > 0).sum()}/{len(per_hour)}")
    print(f"return-weighted: hours with shift > 0: {(dh.shift_ms > 0).sum()}/{len(dh)}, "
          f"< 0: {(dh.shift_ms < 0).sum()}/{len(dh)}")


if __name__ == "__main__":
    main()
