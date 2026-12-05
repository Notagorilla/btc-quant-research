"""Build the research grids from raw collector Parquet, one hour at a time.

Outputs (in derived/):
  grid_1s.parquet     one row per second on the ts_local clock. For each venue (spot, perp)
                      and each delay d in DELAYS_MS: the last top-of-book state received at
                      or before t - d, and cumulative OFI / signed trade volume / trade
                      count up to t - d.
  grid_100ms.parquet  spot and perp mid every 100 ms (for the lead-lag cross-correlation).
  dq_hourly.parquet   per raw partition-hour: message counts, crossed / zero-spread quotes,
                      duplicate and out-of-order ids, latency percentiles, longest silence.

Information boundary: every value at grid time q is computed from rows with
ts_local <= q only (`np.searchsorted(..., side="right") - 1`). Cumulative quantities are
sampled, never summed forward. See tests/test_boundary.py.

Memory: raw data is hundreds of millions of rows, so it is never loaded at once. Hours
are processed in order, keeping only the previous partition in memory (a raw file is
filed under the hour of its first row, so rows of hour H can sit in partition H-1).

Usage:  python -m btcalpha.build_grid
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import CUTOFF, DELAYS_MS, DERIVED_DIR, RAW_DIR, START, to_us

VENUES = {"spot": "binance_spot", "perp": "binance_um"}
BBO_COLS = ["ts_local", "ts_exchange", "update_id", "bid_px", "bid_qty", "ask_px", "ask_qty"]
TRD_COLS = ["ts_local", "ts_exchange", "agg_id", "qty", "is_buyer_maker"]
US = 1_000_000


# ---------------------------------------------------------------- pure helpers
def last_index_at_or_before(ts: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Index of the last row with ts <= q (or -1). ts must be sorted ascending."""
    return np.searchsorted(ts, q, side="right") - 1


def sample(values: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """values[idx] as float, NaN where idx == -1."""
    out = np.full(idx.shape, np.nan)
    ok = idx >= 0
    out[ok] = values[idx[ok]]
    return out


def ofi_increments(bid, bq, ask, aq) -> np.ndarray:
    """Cont-Kukanov-Stoikov order-flow imbalance per top-of-book update (first = 0)."""
    e = np.zeros(len(bid))
    if len(bid) < 2:
        return e
    b0, b1, bq0, bq1 = bid[:-1], bid[1:], bq[:-1], bq[1:]
    a0, a1, aq0, aq1 = ask[:-1], ask[1:], aq[:-1], aq[1:]
    e[1:] = ((b1 >= b0) * bq1 - (b1 <= b0) * bq0
             - (a1 <= a0) * aq1 + (a1 >= a0) * aq0)
    return e


# ---------------------------------------------------------------- raw io
def read_partition(venue: str, kind: str, hour: pd.Timestamp, cols: list[str]) -> pa.Table | None:
    d = RAW_DIR / venue / kind / f"{hour:%Y-%m-%d}" / f"{hour:%H}"
    files = sorted(d.glob("*.parquet")) if d.exists() else []
    if not files:
        return None
    return pq.read_table(files, columns=cols)


def to_numpy(tbl: pa.Table | None, cols: list[str]) -> dict[str, np.ndarray]:
    if tbl is None or tbl.num_rows == 0:
        return {c: np.array([]) for c in cols}
    out = {}
    for c in cols:
        col = tbl.column(c)
        if c == "ts_exchange":
            out[c] = col.to_numpy(zero_copy_only=False).astype("float64")  # nulls -> NaN
        elif c == "is_buyer_maker":
            out[c] = col.to_numpy(zero_copy_only=False).astype(bool)
        else:
            out[c] = col.to_numpy(zero_copy_only=False)
    return out


def owned_rows(a: dict, b: dict, lo_us: int, hi_us: int) -> dict:
    """Rows of partitions a and b with lo <= ts_local < hi, stable-sorted by ts_local."""
    out = {k: np.concatenate([a[k], b[k]]) for k in a}
    keep = (out["ts_local"] >= lo_us) & (out["ts_local"] < hi_us)
    out = {k: v[keep] for k, v in out.items()}
    order = np.argsort(out["ts_local"], kind="stable")
    return {k: v[order] for k, v in out.items()}


# ---------------------------------------------------------------- data quality
def dq_stats(venue_key: str, kind: str, hour: pd.Timestamp, d: dict) -> dict:
    n = len(d["ts_local"])
    rec = {"hour": hour, "venue": venue_key, "kind": kind, "n_msgs": n}
    if n == 0:
        return rec
    ts = np.sort(d["ts_local"])
    rec["max_silence_s"] = float(np.diff(ts).max() / US) if n > 1 else np.nan
    lat = (d["ts_local"] - d["ts_exchange"]) / 1000.0  # ms, NaN if no exchange time
    lat = lat[~np.isnan(lat)]
    rec["has_exchange_ts"] = bool(len(lat))
    if len(lat):
        rec["lat_p50_ms"], rec["lat_p99_ms"] = np.percentile(lat, [50, 99])
        rec["lat_neg_frac"] = float((lat < 0).mean())  # exchange "after" us = clock skew
    ids = d["update_id"] if kind == "bbo" else d["agg_id"]
    rec["n_dup_id"] = int((np.diff(ids) == 0).sum())
    rec["n_id_backwards"] = int((np.diff(ids) < 0).sum())
    if kind == "bbo":
        spread = d["ask_px"] - d["bid_px"]
        rec["n_crossed"] = int((spread < 0).sum())
        rec["n_zero_spread"] = int((spread == 0).sum())
    return rec


# ---------------------------------------------------------------- per-hour grid
TAIL_US = 5 * US   # rows carried into the next hour: enough for the largest delay (1 s)


def empty_tail(cols: list[str], cum_cols: list[str]) -> dict:
    return {c: np.array([]) for c in cols + cum_cols}


def extend_bbo(tail: dict, owned: dict) -> dict:
    """Append this hour's owned BBO rows to the carried tail, with continuous cum OFI."""
    if len(tail["ts_local"]):
        prev = {k: tail[k][-1:] for k in ("bid_px", "bid_qty", "ask_px", "ask_qty")}
        base = tail["ofi_cum"][-1]
    else:
        prev = {k: np.array([]) for k in ("bid_px", "bid_qty", "ask_px", "ask_qty")}
        base = 0.0
    j = {k: np.concatenate([prev[k], owned[k]]) for k in prev}
    inc = ofi_increments(j["bid_px"], j["bid_qty"], j["ask_px"], j["ask_qty"])[len(prev["bid_px"]):]
    owned = dict(owned, ofi_cum=base + np.cumsum(inc))
    return {k: np.concatenate([tail[k], owned[k]]) for k in tail}


def extend_trades(tail: dict, owned: dict) -> dict:
    """Append owned trades to the tail, with continuous cumulative signed volume / count."""
    base_f = tail["flow_cum"][-1] if len(tail["ts_local"]) else 0.0
    base_n = tail["ntr_cum"][-1] if len(tail["ts_local"]) else 0.0
    sign = np.where(owned["is_buyer_maker"].astype(bool), -1.0, 1.0)  # buyer maker -> sell aggressor
    owned = dict(owned,
                 flow_cum=base_f + np.cumsum(sign * owned["qty"]),
                 ntr_cum=base_n + np.arange(1, len(owned["ts_local"]) + 1, dtype=float))
    return {k: np.concatenate([tail[k], owned[k]]) for k in tail}


def trim_tail(full: dict, next_hour_us: int) -> dict:
    """Keep the rows a following hour may still need (last TAIL_US, plus one before)."""
    i = max(0, np.searchsorted(full["ts_local"], next_hour_us - TAIL_US) - 1)
    return {k: v[i:] for k, v in full.items()}


def sample_venue(vkey: str, bbo: dict, trd: dict, g1: np.ndarray, g100: np.ndarray):
    cols = {}
    for dms in DELAYS_MS:
        q = g1 - dms * 1000
        ib = last_index_at_or_before(bbo["ts_local"], q)
        it = last_index_at_or_before(trd["ts_local"], q)
        p, s = f"{vkey}_", f"_d{dms}"
        cols[p + "bid" + s] = sample(bbo["bid_px"], ib)
        cols[p + "ask" + s] = sample(bbo["ask_px"], ib)
        cols[p + "bq" + s] = sample(bbo["bid_qty"], ib)
        cols[p + "aq" + s] = sample(bbo["ask_qty"], ib)
        cols[p + "age_ms" + s] = (q - sample(bbo["ts_local"].astype(float), ib)) / 1000.0
        cols[p + "ofi" + s] = sample(bbo["ofi_cum"], ib)
        cols[p + "flow" + s] = sample(trd["flow_cum"], it)
        cols[p + "ntr" + s] = sample(trd["ntr_cum"], it)
    i100 = last_index_at_or_before(bbo["ts_local"], g100)
    extra = {f"{vkey}_mid": (sample(bbo["bid_px"], i100) + sample(bbo["ask_px"], i100)) / 2,
             f"{vkey}_age_ms": (g100 - sample(bbo["ts_local"].astype(float), i100)) / 1000.0}
    return cols, extra


def main():
    DERIVED_DIR.mkdir(parents=True, exist_ok=True)
    hours = pd.date_range(START.floor("h"), CUTOFF.ceil("h") - pd.Timedelta(hours=1), freq="h")
    start_us, cutoff_us = to_us(START), to_us(CUTOFF)
    prev_part = {v: {"bbo": to_numpy(None, BBO_COLS), "trade": to_numpy(None, TRD_COLS)} for v in VENUES}
    tails = {v: {"bbo": empty_tail(BBO_COLS, ["ofi_cum"]),
                 "trade": empty_tail(TRD_COLS, ["flow_cum", "ntr_cum"])} for v in VENUES}
    frames_1s, frames_100, dq = [], [], []
    t0 = time.time()

    for h in hours:
        h_us, nxt_us = to_us(h), to_us(h + pd.Timedelta(hours=1))
        own_lo, own_hi = max(h_us, start_us), min(nxt_us, cutoff_us)
        g1 = np.arange(to_us(max(h, START.ceil("s"))), own_hi, US, dtype=np.int64)
        g100 = np.arange(g1[0] if len(g1) else own_hi, own_hi, US // 10, dtype=np.int64)
        hour_cols, cols100 = {}, {}
        for vkey, vdir in VENUES.items():
            cur_b = to_numpy(read_partition(vdir, "bbo", h, BBO_COLS), BBO_COLS)
            cur_t = to_numpy(read_partition(vdir, "trade", h, TRD_COLS), TRD_COLS)
            dq.append(dq_stats(vkey, "bbo", h, cur_b))
            dq.append(dq_stats(vkey, "trade", h, cur_t))
            # rows of hour h live in partitions h-1 and h (files are filed by first row)
            bbo = extend_bbo(tails[vkey]["bbo"], owned_rows(prev_part[vkey]["bbo"], cur_b, own_lo, own_hi))
            trd = extend_trades(tails[vkey]["trade"], owned_rows(prev_part[vkey]["trade"], cur_t, own_lo, own_hi))
            cols, extra = sample_venue(vkey, bbo, trd, g1, g100)
            hour_cols.update(cols)
            cols100.update(extra)
            tails[vkey] = {"bbo": trim_tail(bbo, nxt_us), "trade": trim_tail(trd, nxt_us)}
            prev_part[vkey] = {"bbo": cur_b, "trade": cur_t}
        if len(g1):
            frames_1s.append(pd.DataFrame({"t": g1, **hour_cols}))
            frames_100.append(pd.DataFrame({"t": g100, **cols100}))
        print(f"{h:%m-%d %H}:00 done  ({time.time() - t0:.0f}s elapsed)", flush=True)

    grid = pd.concat(frames_1s, ignore_index=True)
    grid.to_parquet(DERIVED_DIR / "grid_1s.parquet", index=False)
    pd.concat(frames_100, ignore_index=True).to_parquet(DERIVED_DIR / "grid_100ms.parquet", index=False)
    pd.DataFrame(dq).to_parquet(DERIVED_DIR / "dq_hourly.parquet", index=False)
    print(f"grid_1s: {len(grid):,} rows, {grid.shape[1]} cols -> {DERIVED_DIR}")


if __name__ == "__main__":
    main()
