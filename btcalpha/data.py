"""Loading the grid with the holdout boundary enforced in one place."""
from __future__ import annotations

import pandas as pd

from .config import CUTOFF, DERIVED_DIR, HOLDOUT_START, to_us


def load_grid(split: str, name: str = "grid_1s.parquet") -> pd.DataFrame:
    """split="pre": rows strictly before HOLDOUT_START only. The holdout's prices are not
    even in memory, so no label or feature can read them.

    split="all": the full window, for the single final holdout evaluation (holdout.py).
    """
    # Filter while reading (Parquet predicate pushdown), so with split="pre" no holdout
    # row is ever materialised in memory, not just dropped afterwards.
    if split == "pre":
        g = pd.read_parquet(DERIVED_DIR / name, filters=[("t", "<", to_us(HOLDOUT_START))])
    elif split == "all":
        g = pd.read_parquet(DERIVED_DIR / name, filters=[("t", "<", to_us(CUTOFF))])
    else:
        raise ValueError(split)
    g = g.sort_values("t").reset_index(drop=True)
    g["time"] = pd.to_datetime(g["t"], unit="us", utc=True)
    return g
