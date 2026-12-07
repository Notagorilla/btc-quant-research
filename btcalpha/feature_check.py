"""Descriptive check of the feature set (DECISIONS M5), pre-holdout only.

Does each feature behave as its mechanism says? Reports, per horizon: univariate Pearson
and rank IC with the target, and the standardised ridge coefficients of models A and B
fitted on all pre-holdout rows (same model as M2). Also the spread in ticks, which
decides whether queue-imbalance theory applies. Nothing here changes the models.

Usage:  python -m btcalpha.feature_check
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import HORIZONS, RESULTS_DIR
from .cv import make_model
from .data import load_grid
from .features import PERP_FEATURES, SPOT_FEATURES, build_features, targets

TICK = {"spot": 0.01, "perp": 0.1}     # Binance BTCUSDT price tick, spot and USD-M perp


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    g = load_grid("pre")
    F, Y = build_features(g), targets(g, HORIZONS)

    spread = []
    for v, tick in TICK.items():
        n = ((g[f"{v}_ask_d0"] - g[f"{v}_bid_d0"]) / tick).round()
        spread.append({"venue": v, "share_1_tick": (n == 1).mean(), "share_2_ticks": (n == 2).mean(),
                       "share_3plus_ticks": (n >= 3).mean()})
    spread = pd.DataFrame(spread)
    spread.to_csv(RESULTS_DIR / "feature_check_spread.csv", index=False)

    rows = []
    allf = SPOT_FEATURES + PERP_FEATURES
    for h in HORIZONS:
        y = Y[f"y{h}"]
        ok = F[allf].notna().all(axis=1) & y.notna()
        X, yy = F.loc[ok, allf], y[ok]
        cA = make_model().fit(X[SPOT_FEATURES].to_numpy(), yy.to_numpy())[-1].coef_
        cB = make_model().fit(X.to_numpy(), yy.to_numpy())[-1].coef_
        for i, c in enumerate(allf):
            rows.append({"horizon_s": h, "feature": c,
                         "ic": float(np.corrcoef(X[c], yy)[0, 1]),
                         "rank_ic": float(X[c].rank().corr(yy.rank())),
                         "coef_A_std": float(cA[i]) if i < len(SPOT_FEATURES) else np.nan,
                         "coef_B_std": float(cB[i])})
    out = pd.DataFrame(rows)
    out.to_csv(RESULTS_DIR / "feature_check.csv", index=False)

    m = F[["s_micro_dev_bps", "s_qi", "s_spread_bps"]].dropna()
    ident = float(m.s_micro_dev_bps.corr(m.s_qi * m.s_spread_bps / 2))
    pd.set_option("display.width", 200)
    print(spread.round(4).to_string(index=False))
    print(f"corr(micro_dev, spread/2 * qi) = {ident:.4f}")
    print(out.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
