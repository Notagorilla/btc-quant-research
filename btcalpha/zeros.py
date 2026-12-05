"""R2 (brief §11 idea 08): is *whether* the spot mid moves easier to predict than *which
way*, and does a hurdle forecast P(move) * E[y | move] beat plain ridge?

Same purged walk-forward folds and spot-only features as model A. Pre-holdout only.

Usage:  python -m btcalpha.zeros
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .config import HORIZONS, RESULTS_DIR, THETAS
from .cv import make_model, walk_forward_splits
from .data import load_grid
from .features import SPOT_FEATURES, build_features, targets
from .metrics import evaluate

C_LOGIT = 1.0   # fixed before seeing results, like ridge alpha (M2)


def make_clf():
    # Scaler fitted inside each training fold, as for ridge.
    return make_pipeline(StandardScaler(), LogisticRegression(C=C_LOGIT, max_iter=1000))


def auc(y, p) -> float:
    return float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else np.nan


def run_horizon(F: pd.DataFrame, y: pd.Series, t_s: np.ndarray, h: int):
    """Return per-fold AUC rows, per-fold forecast metrics, and out-of-sample predictions."""
    X = F.to_numpy()
    yv = y.to_numpy()
    moved = yv != 0
    auc_rows, fc_rows, oos = [], [], []
    for k, tr, te in walk_forward_splits(t_s, h):
        # whether it moves: all rows
        if moved[tr].all() or not moved[tr].any():   # one class: P(move) is just the base rate
            p_move = np.full(len(te), moved[tr].mean())
        else:
            p_move = make_clf().fit(X[tr], moved[tr]).predict_proba(X[te])[:, 1]
        # which way, given it moves: moving rows only, in train and in test
        trm, tem = tr[moved[tr]], te[moved[te]]
        p_up = make_clf().fit(X[trm], yv[trm] > 0).predict_proba(X[tem])[:, 1]
        auc_rows.append({"horizon_s": h, "fold": k,
                         "move_rate_train": moved[tr].mean(), "move_rate_test": moved[te].mean(),
                         "auc_move": auc(moved[te], p_move),
                         "auc_direction": auc(yv[tem] > 0, p_up),
                         "n_test": len(te), "n_test_moved": len(tem)})

        # forecasts: plain ridge (= model A) vs hurdle P(move) * ridge(y | moved)
        plain = make_model().fit(X[tr], yv[tr]).predict(X[te])
        cond = make_model().fit(X[trm], yv[trm]).predict(X[te])
        hurdle = p_move * cond
        for name, yhat in (("ridge_A", plain), ("hurdle", hurdle)):
            fc_rows.append({"horizon_s": h, "fold": k, "model": name,
                            **evaluate(yv[te], yhat, THETAS[h])})
        oos.append(pd.DataFrame({"fold": k, "y": yv[te], "p_move": p_move,
                                 "ridge_A": plain, "hurdle": hurdle}))
    return auc_rows, fc_rows, pd.concat(oos, ignore_index=True)


def summarise(auc_df: pd.DataFrame, fc_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for h, a in auc_df.groupby("horizon_s"):
        d = (a.auc_move - a.auc_direction).to_numpy()
        f = fc_df[fc_df.horizon_s == h].pivot(index="fold", columns="model", values="ic")
        g = (f["hurdle"] - f["ridge_A"]).to_numpy()
        r = fc_df[fc_df.horizon_s == h].pivot(index="fold", columns="model", values="r2_zero")
        rows.append({"horizon_s": h,
                     "auc_move_mean": a.auc_move.mean(), "auc_dir_mean": a.auc_direction.mean(),
                     "auc_gap_mean": d.mean(), "auc_gap_se": d.std(ddof=1) / np.sqrt(len(d)),
                     "auc_gap_folds_positive": f"{(d > 0).sum()}/{len(d)}",
                     "ic_ridge_A_mean": f["ridge_A"].mean(), "ic_hurdle_mean": f["hurdle"].mean(),
                     "ic_gain_mean": g.mean(), "ic_gain_se": g.std(ddof=1) / np.sqrt(len(g)),
                     "ic_gain_folds_positive": f"{(g > 0).sum()}/{len(g)}",
                     "r2_ridge_A_mean": r["ridge_A"].mean(), "r2_hurdle_mean": r["hurdle"].mean()})
    return pd.DataFrame(rows)


def plot(auc_df: pd.DataFrame, oos: dict):
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, h in zip(axes[:2], HORIZONS):
        a = auc_df[auc_df.horizon_s == h].set_index("fold")[["auc_move", "auc_direction"]]
        a.columns = ["whether it moves (y ≠ 0)", "which way, given it moves (y > 0)"]
        a.plot.bar(ax=ax)
        ax.axhline(0.5, color="k", lw=0.8, ls="--")
        ax.set(title=f"Out-of-sample ROC AUC by fold, h = {h} s", xlabel="walk-forward test fold",
               ylabel="ROC AUC (0.5 = no skill)", ylim=(0.4, 1.0))
        ax.legend(fontsize=8)
    # calibration of P(move) at 5 s: predicted vs realised share of moves, by decile
    d = oos[HORIZONS[0]]
    b = d.groupby(pd.qcut(d.p_move, 10, duplicates="drop"), observed=True).agg(
        pred=("p_move", "mean"), real=("y", lambda s: (s != 0).mean()))
    ax = axes[2]
    ax.plot(b.pred, b.real, marker="o")
    ax.plot([0, 1], [0, 1], "k--", lw=0.8)
    ax.set(title=f"Calibration of P(move), h = {HORIZONS[0]} s (deciles)",
           xlabel="predicted probability the mid moves", ylabel="realised share that moved")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "zeros_auc.png", dpi=130)


def main():
    g = load_grid("pre")
    Y = targets(g, HORIZONS)
    F_all = build_features(g)[SPOT_FEATURES]
    auc_rows, fc_rows, oos = [], [], {}
    for h in HORIZONS:
        y = Y[f"y{h}"]
        ok = F_all.notna().all(axis=1) & y.notna()
        t_s = (g.loc[ok, "t"].to_numpy() // 1_000_000).astype(np.int64)
        a, f, o = run_horizon(F_all[ok], y[ok], t_s, h)
        auc_rows += a
        fc_rows += f
        oos[h] = o
        print(f"R2 h={h} done", flush=True)
    auc_df, fc_df = pd.DataFrame(auc_rows), pd.DataFrame(fc_rows)
    auc_df.to_csv(RESULTS_DIR / "zeros_auc_folds.csv", index=False)
    fc_df.to_csv(RESULTS_DIR / "zeros_forecast_folds.csv", index=False)
    s = summarise(auc_df, fc_df)
    s.to_csv(RESULTS_DIR / "zeros_summary.csv", index=False)
    plot(auc_df, oos)
    print(s.T.to_string())


if __name__ == "__main__":
    main()
