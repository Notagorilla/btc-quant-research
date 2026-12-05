"""Evaluation metrics (brief §5.1). y and yhat in basis points."""
from __future__ import annotations

import numpy as np
import pandas as pd


def r2_zero(y, yhat) -> float:
    """1 - SSE / sum(y^2): the benchmark is predicting no move, not the sample mean."""
    y, yhat = np.asarray(y), np.asarray(yhat)
    return float(1 - np.sum((y - yhat) ** 2) / np.sum(y ** 2))


def ic(y, yhat) -> float:
    return float(np.corrcoef(y, yhat)[0, 1]) if np.std(yhat) > 0 else np.nan


def rank_ic(y, yhat) -> float:
    return float(pd.Series(y).corr(pd.Series(yhat), method="spearman"))


def dir_acc(y, yhat, theta: float) -> tuple[float, int]:
    """Share of correct signs among samples with |y| > theta (and a non-zero forecast)."""
    y, yhat = np.asarray(y), np.asarray(yhat)
    m = (np.abs(y) > theta) & (yhat != 0)
    n = int(m.sum())
    return (float((np.sign(y[m]) == np.sign(yhat[m])).mean()) if n else np.nan), n


def rmse(y, yhat) -> float:
    return float(np.sqrt(np.mean((np.asarray(y) - np.asarray(yhat)) ** 2)))


def evaluate(y, yhat, thetas) -> dict:
    out = {"n": len(y), "r2_zero": r2_zero(y, yhat), "ic": ic(y, yhat),
           "rank_ic": rank_ic(y, yhat), "rmse_bp": rmse(y, yhat),
           "zero_label_frac": float(np.mean(np.asarray(y) == 0))}
    for th in thetas:
        acc, n = dir_acc(y, yhat, th)
        out[f"dir_acc_{th:g}bp"] = acc
        out[f"n_{th:g}bp"] = n
    return out
