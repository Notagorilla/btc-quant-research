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
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N_BLOCKS = 5          # 1 training-only block + 4 test folds
EMBARGO_S = 30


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


def cross_validate(X: pd.DataFrame, y: pd.Series, t_s: np.ndarray, horizon: int,
                   alpha: float = 10.0):
    """Return out-of-sample predictions (NaN where not tested) and a per-fold frame."""
    pred = pd.Series(np.nan, index=X.index)
    fold = pd.Series(0, index=X.index)
    for k, tr, te in walk_forward_splits(t_s, horizon):
        model = make_model(alpha).fit(X.iloc[tr], y.iloc[tr])
        pred.iloc[te] = model.predict(X.iloc[te])
        fold.iloc[te] = k
    return pred, fold
