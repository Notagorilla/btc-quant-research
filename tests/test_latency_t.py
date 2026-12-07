import numpy as np
import pandas as pd

from btcalpha.latency_t import mass_median_lag, nearest_pairs, price_changes, return_weighted_delay


def test_price_changes():
    assert price_changes(np.array([1.0, 1.0, 2.0, 2.0, 1.0])).tolist() == [False, False, True, False, True]


def test_nearest_pairs_window():
    k = nearest_pairs(np.array([10, 50, 100]), np.array([8, 13, 200]), window=5)
    assert k.tolist() == [0, -1, -1]          # 10 -> 8 (closer than 13); others too far


def test_mass_median_lag():
    c = np.zeros(21)
    c[10 + 3] = 1.0                           # all mass at k = +3
    assert mass_median_lag(c, 10) == 3


def test_return_weighted_delay_recovers_shift():
    # the same price path received exactly 4 ms after its trade time
    rng = np.random.default_rng(0)
    T = np.sort(rng.choice(np.arange(0, 2_000_000, 1000), 600, replace=False)) + 11_000_000
    px = 100 + np.cumsum(rng.choice([-0.01, 0.01], len(T)))
    df = pd.DataFrame({"ts_trade": T, "ts_local": T + 4000, "price": px})
    num, den = return_weighted_delay(df, 11_000_000, 13_000_000)
    assert mass_median_lag(num / den, 200) == 4
