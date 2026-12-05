"""Purged walk-forward cross-validation.

Why this scheme (DECISIONS M1): samples are 1 s apart but labels look 5 s / 30 s ahead,
so neighbouring samples share most of their future and are far from independent.
Shuffled K-fold would put near-duplicates of test rows into training. Instead:

- the pre-holdout period is cut into contiguous time blocks;
- each block is tested once by a model trained only on earlier blocks (walk-forward,
  which is also how the model would be used in production);
- training rows whose label window (t, t+h] reaches into the test block are dropped,
  plus an extra embargo, so no training label contains test-period prices.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N_BLOCKS = 5          # 1 training-only block + 4 test folds
EMBARGO_S = 30
# Longest look-back of any feature (p_basis_dev_bps: 300 s rolling mean). A training row
# *after* a test block must start this long after the last test label ends, or its
# features would be built from test-period prices (only matters for blocked K-fold).
LOOKBACK_S = 300


def make_model(alpha: float = 10.0):
    # No intercept: features are centred by the scaler, so the forecast is 0 ("no move")
    # at average conditions. A fitted mean return over a few days would be pure noise.
    return make_pipeline(StandardScaler(), Ridge(alpha=alpha, fit_intercept=False))


def walk_forward_splits(t_s: np.ndarray, horizon: int, n_blocks: int = N_BLOCKS,
                        embargo_s: int = EMBARGO_S):
    """Yield (fold, train_idx, test_idx). t_s: sample times in seconds, sorted."""
    edges = np.linspace(t_s[0], t_s[-1] + 1, n_blocks + 1)
    for k in range(1, n_blocks):
        test = np.where((t_s >= edges[k]) & (t_s < edges[k + 1]))[0]
        train = np.where(t_s + horizon + embargo_s <= edges[k])[0]
        yield k, train, test


def rolling_splits(t_s: np.ndarray, horizon: int, n_blocks: int = N_BLOCKS,
                   embargo_s: int = EMBARGO_S):
    """Walk-forward, but train only on the one block before the test block (DECISIONS R3)."""
    edges = np.linspace(t_s[0], t_s[-1] + 1, n_blocks + 1)
    for k in range(1, n_blocks):
        test = np.where((t_s >= edges[k]) & (t_s < edges[k + 1]))[0]
        train = np.where((t_s >= edges[k - 1]) & (t_s + horizon + embargo_s <= edges[k]))[0]
        yield k, train, test


def blocked_kfold_splits(t_s: np.ndarray, horizon: int, n_blocks: int = N_BLOCKS,
                         embargo_s: int = EMBARGO_S):
    """Every block tested once, trained on all other blocks, purged on both sides (R3).

    Before the test block: the training label (t, t+h] must end embargo_s before it starts.
    After it: a training row's label must not overlap any test label, which end up to h
    after the block, and its features (look-back LOOKBACK_S) must not reach back into it.
    """
    edges = np.linspace(t_s[0], t_s[-1] + 1, n_blocks + 1)
    for k in range(n_blocks):
        lo, hi = edges[k], edges[k + 1]
        test = np.where((t_s >= lo) & (t_s < hi))[0]
        before = t_s + horizon + embargo_s <= lo
        after = t_s >= hi + horizon + max(embargo_s, LOOKBACK_S)
        yield k, np.where(before | after)[0], test


def shuffled_splits(t_s: np.ndarray, horizon: int, n_blocks: int = N_BLOCKS, **_):
    """NOT a valid scheme here: shuffled K-fold with no purge. Kept only as a reference to
    show how much overlapping labels inflate the scores (R3)."""
    kf = KFold(n_splits=n_blocks, shuffle=True, random_state=0)
    for k, (train, test) in enumerate(kf.split(t_s)):
        yield k, train, test


SCHEMES = {"expanding": walk_forward_splits, "rolling": rolling_splits,
           "blocked_kfold": blocked_kfold_splits, "shuffled_INVALID": shuffled_splits}


def cross_validate(X: pd.DataFrame, y: pd.Series, t_s: np.ndarray, horizon: int,
                   alpha: float = 10.0, splits=walk_forward_splits):
    """Return out-of-sample predictions (NaN where not tested) and each row's test fold."""
    pred = pd.Series(np.nan, index=X.index)
    fold = pd.Series(-1, index=X.index)
    for k, tr, te in splits(t_s, horizon):
        model = make_model(alpha).fit(X.iloc[tr], y.iloc[tr])
        pred.iloc[te] = model.predict(X.iloc[te])
        fold.iloc[te] = k
    return pred, fold
