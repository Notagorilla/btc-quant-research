"""Validation splits (DECISIONS M1, R3): no training label may overlap a test label, and
in blocked K-fold no training row after a test block may look back into it.

Run:  python -m pytest tests/
"""
import numpy as np
import pytest

from btcalpha.cv import LOOKBACK_S, SCHEMES

T = np.arange(0, 20_000)          # 1 s grid, with a gap to make sure edges are not assumed
T = T[(T < 7_000) | (T > 7_400)]


@pytest.mark.parametrize("scheme", ["expanding", "rolling", "blocked_kfold"])
@pytest.mark.parametrize("h", [5, 30])
def test_no_train_label_overlaps_test(scheme, h):
    seen = []
    for k, tr, te in SCHEMES[scheme](T, h):
        assert len(tr) and len(te) and not np.intersect1d(tr, te).size
        lo, hi = T[te].min(), T[te].max()
        t = T[tr]
        before, after = t[t < lo], t[t > hi]
        assert (before + h < lo).all()                # label (t, t+h] ends before test starts
        assert (after > hi + h + LOOKBACK_S - 1).all() if scheme == "blocked_kfold" else not after.size
        seen.append(te)
    test_rows = np.concatenate(seen)
    assert len(np.unique(test_rows)) == len(test_rows)     # each row tested at most once


def test_blocked_kfold_tests_every_row_once():
    te = np.concatenate([t for _, _, t in SCHEMES["blocked_kfold"](T, 5)])
    np.testing.assert_array_equal(np.sort(te), np.arange(len(T)))


def test_rolling_trains_on_one_block_only():
    sizes = [len(tr) for _, tr, _ in SCHEMES["rolling"](T, 5)]
    exp = [len(tr) for _, tr, _ in SCHEMES["expanding"](T, 5)]
    assert sizes[0] == exp[0] and all(s < e for s, e in zip(sizes[1:], exp[1:]))
