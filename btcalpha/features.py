"""Targets and features on the 1-second grid.

Every feature at row t uses grid rows <= t only: past differences via .shift(k) with k > 0,
rolling windows ending at t (pandas' default right-aligned windows), and no statistic
computed over the whole sample. Feature scaling is fitted inside each CV training fold
(btcalpha.cv), never here.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import STALE_MS

SPOT_FEATURES = [
    "s_spread_bps", "s_qi", "s_micro_dev_bps",
    "s_ret_1s", "s_ret_5s", "s_ret_30s",
    "s_ofi_1s", "s_ofi_5s", "s_flow_1s", "s_flow_5s", "s_ntr_5s", "s_rv_30s",
]
PERP_FEATURES = [
    "p_ret_1s", "p_ret_5s", "p_basis_dev_bps", "p_qi", "p_ofi_1s", "p_flow_1s",
]


def mid(g: pd.DataFrame, v: str, d: int) -> pd.Series:
    return (g[f"{v}_bid_d{d}"] + g[f"{v}_ask_d{d}"]) / 2


def targets(g: pd.DataFrame, horizons=(5, 30)) -> pd.DataFrame:
    """y_h(t) = 1e4 * ln(m(t+h) / m(t)), spot simple mid, sampled at delay 0.

    A label is NaN if the spot quote is stale (inside a data gap) at t or at t+h, or if
    t+h is beyond the end of the frame passed in. Callers pass only the rows they are
    allowed to see, so labels can never read past that boundary.
    """
    m = mid(g, "spot", 0)
    fresh = g["spot_age_ms_d0"] <= STALE_MS
    logm = np.log(m.where(fresh))
    out = pd.DataFrame(index=g.index)
    for h in horizons:
        out[f"y{h}"] = 1e4 * (logm.shift(-h) - logm)   # row t+h minus row t
    return out


def build_features(g: pd.DataFrame, spot_delay: int = 0, perp_delay: int = 0) -> pd.DataFrame:
    """Spot features measured at t - spot_delay, perp features at t - perp_delay (ms)."""
    f = pd.DataFrame(index=g.index)
    ds, dp = spot_delay, perp_delay

    # ---- spot book state
    bid, ask = g[f"spot_bid_d{ds}"], g[f"spot_ask_d{ds}"]
    bq, aq = g[f"spot_bq_d{ds}"], g[f"spot_aq_d{ds}"]
    m = (bid + ask) / 2
    f["s_spread_bps"] = 1e4 * (ask - bid) / m
    f["s_qi"] = (bq - aq) / (bq + aq)
    wmid = (bid * aq + ask * bq) / (bq + aq)        # heavy bid -> toward the ask
    f["s_micro_dev_bps"] = 1e4 * (wmid - m) / m

    # ---- spot past returns and realised volatility
    logm = np.log(m)
    r1 = 1e4 * logm.diff(1)
    f["s_ret_1s"] = r1
    f["s_ret_5s"] = 1e4 * logm.diff(5)
    f["s_ret_30s"] = 1e4 * logm.diff(30)
    f["s_rv_30s"] = np.sqrt((r1 ** 2).rolling(30, min_periods=30).sum())

    # ---- spot flow: differences of cumulative series sampled at t - ds
    ofi, flow, ntr = g[f"spot_ofi_d{ds}"], g[f"spot_flow_d{ds}"], g[f"spot_ntr_d{ds}"]
    f["s_ofi_1s"], f["s_ofi_5s"] = ofi.diff(1), ofi.diff(5)
    f["s_flow_1s"], f["s_flow_5s"] = flow.diff(1), flow.diff(5)
    f["s_ntr_5s"] = ntr.diff(5)

    # ---- perp (lead-lag) features at t - dp
    pm = mid(g, "perp", dp)
    plog = np.log(pm)
    f["p_ret_1s"] = 1e4 * plog.diff(1)
    f["p_ret_5s"] = 1e4 * plog.diff(5)
    basis = 1e4 * (plog - logm)
    f["p_basis_dev_bps"] = basis - basis.rolling(300, min_periods=60).mean()
    pbq, paq = g[f"perp_bq_d{dp}"], g[f"perp_aq_d{dp}"]
    f["p_qi"] = (pbq - paq) / (pbq + paq)
    f["p_ofi_1s"] = g[f"perp_ofi_d{dp}"].diff(1)
    f["p_flow_1s"] = g[f"perp_flow_d{dp}"].diff(1)

    # a feature built from a stale spot quote is not trustworthy either
    stale = g[f"spot_age_ms_d{ds}"] > STALE_MS
    f.loc[stale, :] = np.nan
    return f
