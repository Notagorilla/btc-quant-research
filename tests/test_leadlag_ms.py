"""R4 helpers: FFT cross-correlation, grid returns and the asymmetry statistic.

Run:  python -m pytest tests/
"""
import numpy as np

from btcalpha.leadlag_ms import asymmetry, grid_returns, xcorr_fft


def test_xcorr_fft_matches_direct_sum():
    rng = np.random.default_rng(0)
    x, y = rng.normal(size=300), rng.normal(size=300)
    L = 20
    got = xcorr_fft(x, y, L)
    for j, k in enumerate(range(-L, L + 1)):
        want = sum(y[t + k] * x[t] for t in range(300) if 0 <= t + k < 300)
        assert np.isclose(got[j], want)


def test_known_perp_lead_is_recovered():
    rng = np.random.default_rng(1)
    n, lead = 200_000, 7
    x = rng.normal(size=n) * (rng.random(n) < 0.05)          # sparse perp moves
    y = np.roll(x, lead) + 0.5 * rng.normal(size=n) * (rng.random(n) < 0.05)
    c = xcorr_fft(x, y, 50) / np.sqrt((x @ x) * (y @ y))
    assert np.argmax(c) - 50 == lead                          # spot follows 7 steps later
    assert asymmetry(c, 50, 20) > 0.5
    assert asymmetry(xcorr_fft(y, x, 50) / np.sqrt((x @ x) * (y @ y)), 50, 20) < -0.5


def test_grid_returns_only_use_past_rows():
    ts = np.array([1000, 3000, 3000, 9000])           # us
    px = np.array([100.0, 101.0, 102.0, 103.0])
    grid = np.array([0, 1000, 2000, 3000, 4000, 8999])
    r = grid_returns(ts, px, grid, stale_ms=1e9)
    # no price at 0 -> 0; 1000->2000 flat; 2000->3000 jumps to the LAST row at 3000 (102)
    expect = 1e4 * np.log(np.array([np.nan, 100, 100, 102, 102, 102]))
    np.testing.assert_allclose(r, np.nan_to_num(np.diff(expect)))
    assert r[-1] == 0                                  # the row at 9000 is not visible at 8999
