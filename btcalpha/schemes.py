"""R3 (brief §11 idea 14): does the validation scheme change the R1 conclusion?

Models A (spot only) and B (spot + perp), both horizons, under three defensible schemes
(expanding walk-forward, rolling walk-forward, purged blocked K-fold) and one invalid
reference (shuffled K-fold, no purge). Pre-holdout only.

A and B are fitted on the same rows (both feature sets non-missing), so their per-fold
ICs are paired and the B − A gain is computed fold by fold.

Usage:  python -m btcalpha.schemes
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import HORIZONS, RESULTS_DIR, THETAS
from .cv import SCHEMES, cross_validate
from .data import load_grid
from .features import PERP_FEATURES, SPOT_FEATURES, build_features, targets
from .metrics import evaluate

MODELS = {"A_spot_only": SPOT_FEATURES, "B_spot_plus_perp": SPOT_FEATURES + PERP_FEATURES}


def main():
    g = load_grid("pre")
    Y = targets(g, HORIZONS)
    F_all = build_features(g)[SPOT_FEATURES + PERP_FEATURES]
    fold_rows, pooled_rows = [], []
    for h in HORIZONS:
        y = Y[f"y{h}"]
        ok = F_all.notna().all(axis=1) & y.notna()
        t_s = (g.loc[ok, "t"].to_numpy() // 1_000_000).astype(np.int64)
        yy = y[ok]
        for scheme, splits in SCHEMES.items():
            for name, cols in MODELS.items():
                pred, fold = cross_validate(F_all.loc[ok, cols], yy, t_s, h, splits=splits)
                tested = pred.notna()
                for k in np.unique(fold[tested]):
                    m = tested & (fold == k)
                    fold_rows.append({"horizon_s": h, "scheme": scheme, "model": name,
                                      "fold": int(k), **evaluate(yy[m], pred[m], THETAS[h])})
                pooled_rows.append({"horizon_s": h, "scheme": scheme, "model": name,
                                    **evaluate(yy[tested], pred[tested], THETAS[h])})
            print(f"R3 h={h} {scheme} done", flush=True)
    folds = pd.DataFrame(fold_rows)
    folds.to_csv(RESULTS_DIR / "schemes_folds.csv", index=False)
    pd.DataFrame(pooled_rows).to_csv(RESULTS_DIR / "schemes_pooled.csv", index=False)
    s = summarise(folds)
    s.to_csv(RESULTS_DIR / "schemes_summary.csv", index=False)
    plot(s, pd.DataFrame(pooled_rows))
    print(s.to_string(index=False))


def summarise(folds: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (h, scheme), d in folds.groupby(["horizon_s", "scheme"], sort=False):
        ic = d.pivot(index="fold", columns="model", values="ic")
        r2 = d.pivot(index="fold", columns="model", values="r2_zero")
        gain = (ic["B_spot_plus_perp"] - ic["A_spot_only"]).to_numpy()
        n = len(gain)
        se = lambda v: v.std(ddof=1) / np.sqrt(len(v))
        rows.append({"horizon_s": h, "scheme": scheme, "n_folds": n,
                     "ic_A_mean": ic["A_spot_only"].mean(), "ic_A_se": se(ic["A_spot_only"].to_numpy()),
                     "ic_B_mean": ic["B_spot_plus_perp"].mean(),
                     "r2_A_mean": r2["A_spot_only"].mean(), "r2_B_mean": r2["B_spot_plus_perp"].mean(),
                     "gain_B_minus_A_mean": gain.mean(), "gain_se": se(gain),
                     "gain_folds_positive": f"{(gain > 0).sum()}/{n}",
                     # R3's falsification rule, written down before running
                     "r1_conclusion_flips": bool((gain > 0).sum() >= n - 1 and gain.mean() > se(gain))})
    return pd.DataFrame(rows)


def plot(s: pd.DataFrame, pooled: pd.DataFrame):
    # Fold means are not comparable across schemes (a time block is one regime; a shuffled
    # fold mixes all of them), so the right panel shows IC pooled over all tested rows.
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    for ax, h in zip(axes[1], HORIZONS):
        d = pooled[pooled.horizon_s == h].pivot(index="scheme", columns="model", values="ic")
        d = d.loc[list(dict.fromkeys(pooled.scheme))]
        d.plot.bar(ax=ax, rot=15)
        ax.axhline(0, color="k", lw=0.8)
        ax.set(title=f"IC pooled over all out-of-sample rows, h = {h} s", xlabel="",
               ylabel="out-of-sample IC (pooled)")
        ax.legend(fontsize=8)
    for ax, h in zip(axes[0], HORIZONS):
        d = s[s.horizon_s == h].reset_index(drop=True)
        x = np.arange(len(d))
        ax.errorbar(x - 0.1, d.ic_A_mean, yerr=d.ic_A_se, fmt="o", capsize=3, label="model A: IC")
        ax.errorbar(x + 0.1, d.gain_B_minus_A_mean, yerr=d.gain_se, fmt="s", capsize=3,
                    label="IC(B) − IC(A)")
        ax.axhline(0, color="k", lw=0.8)
        ax.set_xticks(x, d.scheme, rotation=15)
        ax.set(title=f"Same models, four validation schemes, h = {h} s",
               ylabel="out-of-sample IC, fold mean ± s.e.")
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "schemes.png", dpi=130)


if __name__ == "__main__":
    main()
