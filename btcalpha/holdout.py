"""The single holdout evaluation (brief §5.2). Run once, as the last substantive commit.

Final models (A and B, delay 0, alpha fixed during CV) are trained on all pre-holdout
rows and evaluated on the holdout. Training labels come from the pre-holdout frame only,
so no training label can read holdout prices.

Usage:  python -m btcalpha.holdout      (refuses to run twice unless --force)
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from .config import HOLDOUT_START, HORIZONS, RESULTS_DIR, THETAS, to_us
from .cv import make_model
from .data import load_grid
from .features import PERP_FEATURES, SPOT_FEATURES, build_features, targets
from .metrics import evaluate

MODELS = {"A_spot_only": SPOT_FEATURES, "B_spot_plus_perp": SPOT_FEATURES + PERP_FEATURES}
OUT = RESULTS_DIR / "holdout.json"


def main():
    if OUT.exists() and "--force" not in sys.argv:
        sys.exit(f"{OUT} exists: the holdout has already been evaluated once.")
    pre, full = load_grid("pre"), load_grid("all")
    F_pre_all = build_features(pre)
    F_full_all = build_features(full)
    Y_pre, Y_full = targets(pre, HORIZONS), targets(full, HORIZONS)
    is_ho = full["t"] >= to_us(HOLDOUT_START)

    results = {"holdout_start": str(HOLDOUT_START), "rows": {}}
    for h in HORIZONS:
        for name, cols in MODELS.items():
            Xtr, ytr = F_pre_all[cols], Y_pre[f"y{h}"]
            ok = Xtr.notna().all(axis=1) & ytr.notna()
            model = make_model().fit(Xtr[ok], ytr[ok])
            Xte, yte = F_full_all.loc[is_ho, cols], Y_full.loc[is_ho, f"y{h}"]
            ok_te = Xte.notna().all(axis=1) & yte.notna()
            yhat = model.predict(Xte[ok_te])
            res = evaluate(yte[ok_te].values, yhat, THETAS[h])
            res["train_rows"] = int(ok.sum())
            results["rows"][f"h{h}_{name}"] = res
            print(f"h={h}s {name}: " + ", ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}"
                                                 for k, v in res.items()))
    OUT.write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
