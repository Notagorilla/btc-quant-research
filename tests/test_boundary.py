"""Information-boundary tests: nothing at time t may depend on data after t.

Run:  python -m pytest tests/
"""
import numpy as np
import pandas as pd

from btcalpha.build_grid import last_index_at_or_before, ofi_increments, sample
from btcalpha.features import build_features, targets


def test_sampling_uses_rows_at_or_before_query():
    ts = np.array([10, 20, 20, 30])
    v = np.array([1.0, 2.0, 3.0, 4.0])
    q = np.array([5, 10, 19, 20, 29, 30, 99])
    got = sample(v, last_index_at_or_before(ts, q))
    # at q=20 the *last* row stamped 20 counts; a row stamped 30 is invisible at q=29
    np.testing.assert_array_equal(got, [np.nan, 1.0, 1.0, 3.0, 3.0, 4.0, 4.0])


def test_ofi_matches_formula_by_hand():
    bid = np.array([100.0, 100.0, 100.1, 100.0])
    bq = np.array([1.0, 3.0, 2.0, 5.0])
    ask = np.array([100.2, 100.2, 100.2, 100.1])
    aq = np.array([1.0, 1.0, 4.0, 2.0])
    e = ofi_increments(bid, bq, ask, aq)
    # step 1: bid same (+3 - 1), ask same (-1 + 1) -> +2
    # step 2: bid up (+2), ask same (-4 + 1) -> -1
    # step 3: bid down (-2), ask down (-2) -> -4
    np.testing.assert_allclose(e, [0.0, 2.0, -1.0, -4.0])


def _fake_grid(n=600, seed=0):
    rng = np.random.default_rng(seed)
    g = pd.DataFrame({"t": np.arange(n) * 1_000_000})
    for v in ("spot", "perp"):
        m = 97000 * np.exp(np.cumsum(rng.normal(0, 1e-4, n)))
        for d in (0, 10, 50, 100, 250, 500, 1000):
            g[f"{v}_bid_d{d}"], g[f"{v}_ask_d{d}"] = m - 0.05, m + 0.05
            g[f"{v}_bq_d{d}"], g[f"{v}_aq_d{d}"] = rng.lognormal(size=n), rng.lognormal(size=n)
            g[f"{v}_age_ms_d{d}"] = 1.0
            for c in ("ofi", "flow", "ntr"):
                g[f"{v}_{c}_d{d}"] = np.cumsum(rng.normal(size=n))
    return g


def test_features_ignore_the_future():
    g = _fake_grid()
    cut = 400
    g2 = g.copy()
    num = g2.columns.drop("t")
    g2.loc[cut + 1:, num] = g2.loc[cut + 1:, num] * 1.5 + 3   # vandalise everything after t
    f1, f2 = build_features(g, 0, 50), build_features(g2, 0, 50)
    pd.testing.assert_frame_equal(f1.iloc[: cut + 1], f2.iloc[: cut + 1])


def test_target_is_forward_return_of_spot_mid():
    g = _fake_grid()
    y = targets(g, (5,))["y5"]
    m = (g.spot_bid_d0 + g.spot_ask_d0) / 2
    assert np.isclose(y.iloc[10], 1e4 * np.log(m.iloc[15] / m.iloc[10]))
    assert y.iloc[-5:].isna().all()          # no label without a future inside the frame
