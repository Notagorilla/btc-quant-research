"""All pre-holdout experiments: baseline, perp lead-lag model, latency decay, stability,
ridge alpha check and a break-even cost curve. Never touches the holdout.

Usage:  python -m btcalpha.run_cv
"""
from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import DELAYS_MS, HORIZONS, RESULTS_DIR, THETAS
from .cv import cross_validate
from .data import load_grid
from .features import PERP_FEATURES, SPOT_FEATURES, build_features, targets
from .metrics import evaluate, ic

MODELS = {"A_spot_only": SPOT_FEATURES, "B_spot_plus_perp": SPOT_FEATURES + PERP_FEATURES}


def run_one(g, Y, h, cols, spot_delay=0, perp_delay=0, alpha=10.0):
    F = build_features(g, spot_delay, perp_delay)[cols]
    y = Y[f"y{h}"]
    ok = F.notna().all(axis=1) & y.notna()
    X, yy = F[ok], y[ok]
    t_s = (g.loc[ok, "t"].values // 1_000_000).astype(np.int64)
    pred, fold = cross_validate(X, yy, t_s, h, alpha)
    tested = pred.notna()
    df = pd.DataFrame({"time": g.loc[ok, "time"], "y": yy, "yhat": pred, "fold": fold})[tested]
    per_fold = []
    for k, d in df.groupby("fold"):
        per_fold.append({"fold": int(k), **evaluate(d.y, d.yhat, THETAS[h])})
    pooled = evaluate(df.y, df.yhat, THETAS[h])
    return df, pd.DataFrame(per_fold), pooled, int(ok.sum()), int(len(ok))


def fold_ic(pf: pd.DataFrame):
    return pf["ic"].mean(), pf["ic"].std(ddof=1) / np.sqrt(len(pf))


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    g = load_grid("pre")
    Y = targets(g, HORIZONS)
    summary, folds_all, decay_rows, day_rows = [], [], [], []
    preds = {}

    # ---- 1. baseline vs perp model, delay 0
    for h in HORIZONS:
        for name, cols in MODELS.items():
            df, pf, pooled, n_ok, n_all = run_one(g, Y, h, cols)
            preds[(h, name)] = df
            m, se = fold_ic(pf)
            summary.append({"horizon_s": h, "model": name, **pooled,
                            "fold_ic_mean": m, "fold_ic_se": se,
                            "usable_rows": n_ok, "grid_rows": n_all})
            pf.insert(0, "model", name)
            pf.insert(0, "horizon_s", h)
            folds_all.append(pf)
            for day, d in df.groupby(df.time.dt.date):
                day_rows.append({"horizon_s": h, "model": name, "date": str(day),
                                 "n": len(d), "ic": ic(d.y, d.yhat)})
    pd.DataFrame(summary).to_csv(RESULTS_DIR / "cv_summary.csv", index=False)
    pd.concat(folds_all).to_csv(RESULTS_DIR / "cv_folds.csv", index=False)
    pd.DataFrame(day_rows).to_csv(RESULTS_DIR / "cv_by_day.csv", index=False)

    # ---- 2. latency decay: perp features delayed by d; and everything delayed by d
    for h in HORIZONS:
        base = pd.concat(folds_all).query("horizon_s == @h and model == 'A_spot_only'")["ic"].values
        for d in DELAYS_MS:
            for mode, (ds, dp) in {"perp_delayed": (0, d), "all_delayed": (d, d)}.items():
                _, pf, pooled, _, _ = run_one(g, Y, h, MODELS["B_spot_plus_perp"], ds, dp)
                gain = pf["ic"].values - base if mode == "perp_delayed" else pf["ic"].values
                decay_rows.append({"horizon_s": h, "mode": mode, "delay_ms": d,
                                   "pooled_ic": pooled["ic"], "pooled_r2_zero": pooled["r2_zero"],
                                   "fold_mean": gain.mean(),
                                   "fold_se": gain.std(ddof=1) / np.sqrt(len(gain))})
            print(f"decay h={h} d={d}ms done", flush=True)
    decay = pd.DataFrame(decay_rows)
    decay.to_csv(RESULTS_DIR / "latency_decay.csv", index=False)

    # ---- 3. ridge alpha check (model B, delay 0)
    alpha_rows = []
    for h in HORIZONS:
        for a in (0.1, 10.0, 1000.0, 1e5):
            _, pf, pooled, _, _ = run_one(g, Y, h, MODELS["B_spot_plus_perp"], alpha=a)
            alpha_rows.append({"horizon_s": h, "alpha": a, "pooled_ic": pooled["ic"],
                               "pooled_r2_zero": pooled["r2_zero"]})
    pd.DataFrame(alpha_rows).to_csv(RESULTS_DIR / "alpha_check.csv", index=False)

    # ---- 4. break-even cost curve (crude; non-overlapping trades every h seconds)
    cost_rows = []
    for h in HORIZONS:
        df = preds[(h, "B_spot_plus_perp")]
        sub = df.iloc[::h]                       # one decision every h s: no overlapping holds
        for q in (0.0, 0.5, 0.8, 0.9):           # trade only the top (1-q) of |forecast|
            thr = sub.yhat.abs().quantile(q)
            tr = sub[sub.yhat.abs() >= thr]
            gross = np.sign(tr.yhat) * tr.y      # bp per trade, before costs
            for c in np.arange(0, 3.01, 0.25):   # round-trip cost in bp
                cost_rows.append({"horizon_s": h, "quantile": q, "cost_bp": c,
                                  "n_trades": len(tr), "net_bp_per_trade": gross.mean() - c})
    pd.DataFrame(cost_rows).to_csv(RESULTS_DIR / "breakeven.csv", index=False)

    plot_all(pd.DataFrame(summary), pd.concat(folds_all), decay, pd.DataFrame(cost_rows))
    print(pd.DataFrame(summary)[["horizon_s", "model", "r2_zero", "ic", "fold_ic_mean",
                                 "fold_ic_se", "rmse_bp"]].to_string(index=False))


def plot_all(summary, folds, decay, cost):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, h in zip(axes, HORIZONS):
        f = folds[folds.horizon_s == h].pivot(index="fold", columns="model", values="ic")
        f.plot.bar(ax=ax)
        ax.axhline(0, color="k", lw=0.8)
        ax.set(title=f"Out-of-sample IC by fold, h = {h} s", xlabel="walk-forward test fold",
               ylabel="IC (Pearson)")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "ic_by_fold.png", dpi=130)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, h in zip(axes, HORIZONS):
        d = decay[(decay.horizon_s == h) & (decay["mode"] == "perp_delayed")]
        x = np.array(d.delay_ms) + 1
        ax.errorbar(x, d.fold_mean, yerr=d.fold_se, marker="o", capsize=3)
        ax.axhline(0, color="k", lw=0.8)
        ax.set_xscale("log")
        ax.set_xticks(x, [str(v) for v in d.delay_ms])
        ax.set(title=f"IC gain of perp features vs delay, h = {h} s",
               xlabel="delay applied to perp features (ms)",
               ylabel="IC(model B) − IC(model A), fold mean ± s.e.")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "latency_decay.png", dpi=130)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, h in zip(axes, HORIZONS):
        for q, d in cost[cost.horizon_s == h].groupby("quantile"):
            ax.plot(d.cost_bp, d.net_bp_per_trade, marker=".", label=f"top {100 * (1 - q):.0f}% |forecast|")
        ax.axhline(0, color="k", lw=0.8)
        ax.set(title=f"Break-even cost, h = {h} s (pre-holdout CV)",
               xlabel="assumed round-trip cost (bp)", ylabel="net P&L per trade (bp)")
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "breakeven.png", dpi=130)


if __name__ == "__main__":
    main()
