Xiaoheng (Olivia) Zhu · xz4220@outlook.com

# BTC short-horizon alpha: does the perp lead spot?

I captured 96.7 hours of live Binance BTCUSDT spot and USDⓈ-M perpetual data (top of book
and trades, both venues) from a VPS in Tokyo. From it I built a 1-second research grid and
forecast the spot mid-price 5 s and 30 s ahead under purged walk-forward validation. The
research question, written down before any modelling, was whether the perpetual leads
spot, and how fast that lead decays with latency (brief §11, ideas 03 and 12).

## What I found

1. **A small, real baseline signal.** Ridge on spot-only microstructure features has a
   positive R² against zero on the holdout (evaluated once for these models): **+0.010 at 5 s, +0.004 at 30 s**
   (IC 0.10 and 0.06).
2. **The perp adds nothing at 5 s or 30 s, and R1 is refuted.** Perp features do not
   improve the forecast in CV or on the holdout. The gain is flat in feature delay from
   0 to 1000 ms, and 100 ms cross-correlations peak at zero lag.
3. **Perp and spot trade returns correlate most at +2 ms, perp first.** On raw trade
   ticks timestamped by Binance's own trade clock, the 1 ms cross-correlation peaks at
   +2 ms. The cumulative asymmetry over ±50 ms favours the perp in 76 of 78 pre-holdout
   hours and in 20 of 20 holdout hours. The same trades on my receive clock agree in
   direction (78 of 78 hours), but part of that is my receive path, which shifts the
   curve towards the perp by ~1 ms in a typical hour. For *mid quotes* on my receive
   clock the peak is also at +1–2 ms, but the cumulative asymmetry is negative, for
   reasons I cannot yet separate (DECISIONS, R4 follow-up). Findings 2 and 3 fit together: a
   2 ms effect is over long before any 1-second feature can see it.
4. **The choice of validation scheme decides the story.** Three time-aware schemes
   agree that the perp adds nothing. Shuffled K-fold "finds" a significant perp gain
   (5 of 5 folds) and inflates IC by up to 45 %.
5. **Nothing survives costs as a taker.** Gross edge is 0.4–0.9 bp per trade, so the
   break-even round-trip cost is below 1 bp, against a ~5 bp retail taker fee.

> **Holdout disclosure (brief §5.2).** The holdout (last 20 % of the window, from
> 3 Dec 19:34:04 UTC) was evaluated once for the final models A and B (commit
> `cb8e795`). Afterwards I added R4, a descriptive millisecond lead-lag measurement. Its
> pre-registration (commit `754f52d`) declared one out-of-sample check on the holdout
> period, and that check was run once. **So the holdout has been looked at twice, and
> the model evaluation is not my last substantive commit.** Models A and B were not
> changed or re-evaluated after H1. Details: DECISIONS H1, R4.

## Headline numbers

The target is exactly as specified: y = 10⁴ · ln(m(t+h)/m(t)), where m is the simple
mid of BTCUSDT spot on a 1 s grid on the local receive clock. "CV" means expanding-window
purged walk-forward on the pre-holdout 80 % (4 test folds). Directional accuracy is
measured on |y| > θ.

| h | model | CV R²_zero | CV IC (pooled) | CV IC per fold, mean ± s.e. | CV dir. acc. | **holdout R²_zero** | **holdout IC** | holdout dir. acc. | holdout RMSE |
|---|---|---|---|---|---|---|---|---|---|
| 5 s | A: spot only | +0.0137 | 0.118 | 0.196 ± 0.041 | 0.624 (θ=1bp) | **+0.0101** | **0.100** | 0.564 (θ=1bp) | 5.73 bp |
| 5 s | B: spot + perp | −0.0022 | 0.088 | 0.197 ± 0.055 | 0.631 | +0.0108 | 0.104 | 0.565 | 5.73 bp |
| 30 s | A: spot only | +0.0023 | 0.055 | 0.098 ± 0.021 | 0.540 (θ=5bp) | **+0.0036** | **0.062** | 0.517 (θ=5bp) | 14.42 bp |
| 30 s | B: spot + perp | −0.0148 | 0.015 | 0.093 ± 0.035 | 0.548 | +0.0032 | 0.058 | 0.516 | 14.43 bp |

- Sensitivity to θ (0.5/1/2 bp at 5 s, 1/2/5 bp at 30 s), per-fold and per-day numbers:
  `results/cv_summary.csv`, `cv_folds.csv`, `cv_by_day.csv`, `holdout.json`.
- **Stability.** IC per fold at 5 s is 0.22, 0.26, 0.23 and then **0.07** in fold 4. Fold
  4 is 3 Dec, a high-volatility day with 2–3× the usual label std. Pooled numbers are
  dominated by that block, which is why pooled IC sits well below the fold mean. The
  holdout (3–4 Dec) resembles fold 4: only 1.8 % of 5 s labels are zero, versus 21 % in
  CV.
- The R² of model B in CV is negative while its fold-mean IC equals A's. B is slightly
  better in the three calm folds and much worse in fold 4. This was observed after the
  fact and is not tested (DECISIONS R3).

## Research questions and results

Each question has its hypothesis, mechanism and falsification rule committed **before**
its code was run on real data (see the commit order in `git log`). Full write-ups are in
DECISIONS.md.

| | question (brief §11) | when stated | verdict | key evidence |
|---|---|---|---|---|
| **R1** | Does the perp lead spot at 5 s / 30 s, and how fast does that decay with latency? (03, 12) | before any modelling | **refuted** | B − A IC gain inside its s.e.; flat decay curve; 100 ms xcorr peaks at 0 (`latency_decay.png`, `leadlag_xcorr.png`) |
| D8 | Is the apparent "spot first" asymmetry at 100 ms my collector? | after R1 results | likely, but confounded with quiet hours | vanishes in hours with perp p99 receive latency < 100 ms |
| **R2** | Is *whether* spot moves easier to predict than *which way*? (08) | after R1 results, before running | **mostly refuted** | at 5 s, direction AUC 0.71–0.76 > move AUC 0.64–0.67 in 3 of 4 folds; hurdle gain < s.e. (`zeros_auc.png`) |
| **R3** | Does the validation scheme change the R1 conclusion? (14) | after R1 results, before running | **no, for every defensible scheme** | expanding, rolling and purged blocked K-fold agree; shuffled K-fold would flip R1 (`schemes.png`) |
| **R4** | Does the perp lead at 1 ms? On which clock? (03) | **after the holdout**, before running | **trade-return correlation peaks at +2 ms, perp first, on both clocks; confirmed on the holdout period** (exchange clock); no clear volatility dependence on the exchange clock; local mid quotes: peak +1–2 ms but negative cumulative asymmetry | trades, exchange clock: asymmetry +0.207 ± 0.012 (pre), +0.223 ± 0.018 (holdout); same trades, local clock: +0.322 ± 0.014, partly my receive path (post-hoc follow-up) (`leadlag_ms.png`, `latency_t.csv`) |

R2–R4 were added after R1's results had been seen. They are labelled as such, and none
of them changed the models.

**Caveat on R4.** The local-quote and exchange-trade curves differ in clock *and* series.
Two post-hoc checks on pre-holdout data separate them (DECISIONS, R4 follow-up). The
same trades on my receive clock agree in direction, so the quote/trade difference, not
the clock, drives the negative quote asymmetry. Weighted by returns, spot's price moves
reach my box later than the perp's in most hours (~1 ms in a typical hour, 46 of 78
hours), which explains part of the stronger local-trade result. So the size of the lead
can only be read on Binance's trade time, where a possible offset between the spot and
futures engine clocks remains the main limit. Trade time T has 1 ms resolution.

## Economics (brief §5.3)

`results/breakeven.png`: one non-overlapping trade every h seconds, priced mid to mid,
from the CV predictions of model B. If every forecast is traded, gross edge is 0.41 bp
per trade at 5 s and 0.42 bp at 30 s. Trading only the strongest 10–20 % of forecasts
raises it to 0.8–0.9 bp, but those thresholds are chosen from the whole test period's
forecasts (a look-ahead in the trading rule), so they are an ex-post magnitude, not a
tradable rule. The break-even round-trip cost is therefore below 1 bp, and about 0.4 bp
for the rule with no look-ahead.
A retail taker pays ~5 bp, so this is at most an input to a maker's quote skew (idea 13,
not done). Spread crossing, queue position and fills are not modelled.

## Data and data quality

Full report: `results/data_quality.md` (regenerated by `python -m btcalpha.dq`).

- **Window:** 30 Nov 14:14:18 → 4 Dec 14:54:00 UTC, **96.7 h**. 7.05 GB of zstd Parquet.
  Messages in the window: perp bookTicker 320.8 M, spot bookTicker 116.8 M,
  perp aggTrade 20.0 M, spot aggTrade 9.9 M.
- **Message rates (msg/s, median minute):** perp BBO 722, spot BBO 253, perp trades 27,
  spot trades 17. The perp updates 3–4× as often as spot. No minute had a stream with zero
  messages.
- **Gaps:** three process restarts (Ubuntu unattended-upgrades restarting services at
  ~06:25 UTC, DECISIONS D5) cost 7.2 s of *process* downtime (99.998 % process uptime).
  *Stream* silences around those seams were longer, 11–16 s per restart, because of
  reconnecting and the first messages arriving. There were also two disconnects:
  3 Dec 12:01 (7–14 s silence) and 4 Dec 14:29 (36–60 s, inside the holdout period).
  Grid points whose last spot quote is older than 2 s are dropped: 47 of 278,386
  pre-holdout points (0.017 %). Only the label's end points are checked: 4 (5 s) and
  103 (30 s) kept labels span a gap with fresh end points, and perp quotes are not
  freshness-checked separately (none used is older than 2 s; DECISIONS L1).
- **Receive latency (ts_local − ts_exchange):** median 3–4 ms. But the perp bookTicker
  p99 reached **27 s** in its worst hour: my 1-vCPU collector backlogs on the heavy perp
  stream in busy hours. This is the root of D8 and a candidate cause of the reversed
  quote order in R4. Hourly stats are per raw partition (a file is filed under the hour
  of its first message), not exact clock hours.
  0.1–0.5 % of latencies are negative, which is clock skew between my box and the
  exchange (chrony offset ~3 ms).
- **Book sanity:** 0 crossed quotes, 0 zero spreads, 0 duplicate or backwards update ids
  on either venue.
- **Spot bookTicker carries no exchange timestamp**, so for spot quotes only the local
  clock and update ids exist. Spot *trades* do carry Binance's trade time, which is what
  makes the exchange-clock measurement in R4 possible.
- **Binance futures routing (D2):** since March 2026, `bookTicker` is only on
  `/public` and `aggTrade` only on `/market`. The collector opens three connections and
  alerts on any silent stream.

**Hardware:** 1 vCPU Vultr VPS in Tokyo (Binance's matching engines are in AWS Tokyo),
systemd, chrony. All data is my own capture. No historical archive data was used.

## Method in brief

- **Grid** (`btcalpha/build_grid.py`): one row per second on the local receive clock.
  For each venue and each feature delay (0–1000 ms) it holds the last top of book
  received at or before t − d, plus cumulative OFI, signed volume and trade count.
  Raw data is processed hour by hour, because it never fits in memory (D6).
- **Information boundary** (§3.3): every grid value uses rows with `ts_local ≤ t`
  (`searchsorted(..., side="right") − 1`). Features use only backward differences and
  right-aligned windows, and scaling is fitted inside each training fold.
  `tests/test_boundary.py` vandalises all data after t and checks that no feature at
  ≤ t changes. The holdout boundary is enforced in one place, `btcalpha/data.py`.
- **Features** (`btcalpha/features.py`, DECISIONS M2): spread, queue imbalance, size-weighted mid
  deviation, past returns, 30 s realised vol, OFI and signed trade flow over 1 s and 5 s,
  and trade count. Perp block: perp returns, spot–perp basis deviation from its 5-minute
  mean, perp queue imbalance, OFI and flow. Why each, with references and a check
  against the data: DECISIONS M5. The key fact is that BTCUSDT's spread is one tick
  99.5 % of the time, so changes in the best queues matter most for the next mid move. That makes
  queue imbalance the natural main predictor (Cont & de Larrard 2013), and it is the
  strongest feature here.
- **Model:** ridge with α = 10, fixed before seeing results (insensitive across
  0.1–10³, `alpha_check.csv`), and **no intercept**, so the forecast is "no move" at
  average conditions.
- **Overlapping labels** (§3.4): consecutive labels share 4 s or 29 s of future.
  Validation is walk-forward on 5 contiguous blocks. Training rows whose label window
  reaches the test block are purged, with a 30 s embargo on top. Uncertainty is reported
  as fold-to-fold s.e., not as a t-stat on ~220k overlapping rows (DECISIONS M1). R3 shows what
  goes wrong otherwise.

## Architecture and operating notes

**Data flow.**
```
3 WebSocket connections ─► 4 streams ─► Parquet, hourly partitions ─► 1 s grid ─► features + labels ─► purged walk-forward ─► results/ ─► notebook
  spot  /stream: bookTicker + aggTrade        (collector/)          (build_grid)   (features)        (cv, run_cv, holdout)
  perp  /public: bookTicker
  perp  /market: aggTrade
                                              └─► 100 ms grid ─► R1 cross-correlation, D8   (leadlag)       descriptive
                                              └─► raw ticks, 1 ms ─► R4 lead-lag, receive delay (leadlag_ms, latency_t)   descriptive
```
The forecasting models use only the 1 s grid. The 100 ms and 1 ms lead-lag analyses are
separate descriptive branches and feed no model.

**Timestamps.** All are stored as integer microseconds since the epoch, UTC.

| field | source | meaning | used for |
|---|---|---|---|
| `ts_local` | my box, `time.time_ns()` | taken when `ws.recv()` returns, **before** the message is parsed. It includes the network path, the kernel and any queueing in the single asyncio loop (D8) | the information boundary: everything the models see at t has `ts_local ≤ t`; the 1 s grid; R4 "local" curves |
| `ts_exchange` | Binance field `E` (event time) | when Binance emitted the message. **Empty for spot bookTicker**: that payload has no timestamp (brief §2.5) | receive-latency statistics (`ts_local − E`) |
| `ts_trade` | Binance field `T` (trade time) on aggTrade | when the trade matched; whole milliseconds | R4 "exchange" curves; `latency_t` |
| `ts_transact` | Binance field `T` on perp bookTicker | matching-engine transaction time of the quote | stored, not used |

**Failure handling, and what each part guards against.**

| mechanism | guards against |
|---|---|
| per-connection reconnect with exponential back-off (1 → 30 s); a connection with no message for 30 s is treated as dead | dropped or half-open sockets |
| `session` column, incremented on every reconnect | stitching across a reconnect without noticing: the seam is visible in the data |
| per-minute message counts per stream; a stream with 0 messages is flagged SILENT (optional Telegram alert) | Binance accepting a subscription and routing it nowhere (D2) |
| buffer in memory, flush every 60 s to `*.tmp`, then atomic `os.replace` | half-written files after a crash; at most 60 s lost on a hard kill |
| systemd `Restart=always` | the process dying (D5: daily unattended-upgrade restarts) |

Three things are reported separately, because they differ. *Process up*: 7.2 s of
downtime from three restarts. *Stream delivering*: 11–16 s of silence around each
restart, and 7–14 s and 37–60 s around the two disconnects of the perp-quote
connection. *Data on disk*:
all silences are measured on the Parquet files, so a failed write would show up as a
silence too (table in `results/data_quality.md`). Known weak spots in the failure paths
are listed in DECISIONS L1.

**Scope.** A 10-level depth book is a SHOULD in brief §2.2. It was deliberately left out
because the research question needs only best bid/offer and trades, and a correct depth
book is the riskiest collector code (D4).

## How to run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests/                  # boundary, split, lead-lag and latency tests (19)
```

**Collector** (Python 3.12; runs anywhere Binance is reachable):
```bash
python collector/collector.py            # writes data/ and logs/; Ctrl-C flushes and stops
python collector/check_data.py           # row counts and time span, from Parquet footers only
```
On the VPS it runs under systemd (`collector/raven-collector.service`, `Restart=always`).
Optional Telegram alerts read `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` from
`/etc/raven-collector.env`, never from the repo.

**Research pipeline on the sample.** `sample/` holds one clean pre-holdout hour
(1 Dec 23:00 UTC) of all four raw streams plus the collector logs: 37 MB, more than the
brief's "a few MB", because the perp quote stream alone runs at ~900 msg/s and an hour is
the smallest unit every analysis can run on. It reproduces the whole pipeline in under a
minute. With one hour the numbers are not meaningful; the point is that the code runs.
```bash
D=$(mktemp -d) && cp -r sample/. "$D"/    # fresh directory; outputs go to $D/derived, $D/results
export RAVEN_ROOT="$D" RAVEN_START="2026-12-01 23:00:00" RAVEN_CUTOFF="2026-12-02 00:00:00"
set -e                                    # stop at the first module that fails
for m in build_grid dq run_cv zeros schemes leadlag leadlag_ms latency_t feature_check; do
  python -m btcalpha.$m
done
ls "$D/derived" "$D/results"
```
**Pass criterion:** every module exits 0, and these exist:
- `derived/`: `grid_1s.parquet`, `grid_100ms.parquet`, `dq_hourly.parquet`;
- `results/`: `data_quality.md`; `cv_summary.csv`, `cv_folds.csv`, `cv_by_day.csv`,
  `alpha_check.csv`, `latency_decay.csv`, `breakeven.csv`; `zeros_summary.csv`;
  `schemes_summary.csv`; `leadlag_xcorr.csv`; `leadlag_ms_summary.csv`; `latency_t.csv`;
  `feature_check.csv`; and the matching `.png` figures (29 files in all).

**On the full capture** (same commands without the environment variables). Run as
modules from the repo root (`python -m btcalpha.run_cv`, not `python btcalpha/run_cv.py`):
`build_grid` (several minutes) → `dq` → `run_cv` (~3 min) → `zeros`, `schemes`, `leadlag`
(seconds) → `leadlag_ms`, `latency_t` (~3 min each). `holdout` and `leadlag_ms --holdout` have already run
once and refuse to run again.

**Notebook:** `notebook.ipynb` reads the tables and figures in `results/` and tells the
story. It contains no modelling logic.

## Repository layout

```
collector/        live WebSocket collector, footer-only data check, systemd unit
btcalpha/         research package (importable; every result is produced here)
  config.py         paths, research window, holdout split: single source of truth
  data.py           grid loader; the holdout boundary is enforced here
  build_grid.py     raw ticks -> 1 s and 100 ms grids + hourly data-quality stats
  features.py       targets and features
  cv.py             purged walk-forward + the R3 alternative schemes
  metrics.py        R²_zero, IC, rank IC, directional accuracy, RMSE
  run_cv.py         baseline, perp model, latency decay, alpha check, break-even
  zeros.py          R2      schemes.py   R3      leadlag.py   R1 xcorr + D8
  leadlag_ms.py     R4      holdout.py   H1      dq.py        data-quality report
  latency_t.py      receive delay of trades vs trade time (R4 follow-up)
  feature_check.py  feature ICs, coefficients and spread in ticks (M5)
  make_sample.py    cuts the sample
tests/            information boundary, validation splits, lead-lag helpers
results/          every table and figure cited here
sample/           one hour of raw data + logs
logs/             collector events and per-minute stream counts (input of dq.py)
notebook.ipynb    the narrative
DECISIONS.md      research questions, choices, dead ends, results, in order
AI_USAGE.md       how AI tools were used
```

## What I would do with another week (ranked)

1. **Measure the 2 ms lead properly.** Use the Hoffmann–Rosenbaum–Yoshida lead-lag
   estimator on raw events instead of a 1 ms grid. Bound the spot/futures engine clock
   offset, for example by comparing the futures bookTicker transaction time with
   futures trade time around the same events. Use perp quotes on the exchange clock,
   not only trades. Fix the trade ids first and build both clocks' grids from the same
   set, and check sensitivity to quiet vs price-moving periods.
2. **Fix the collector's timing before chasing any sub-second signal.** Run one process
   per stream (or at least per venue) on a box with more than one core, and log queue
   depth. The perp stream's receive latency reached a p99 of 27 s in busy hours, a
   candidate cause of the reversed quote order in R4.
3. **Test, with a pre-registered split, whether perp features help in calm regimes and
   break in volatile ones.** This is the R3 post-hoc observation. It needs many more days
   and more than one volatile episode on each side of the split.
4. **Better inputs for the same mechanisms** (DECISIONS M5): rank- or clip-transformed
   features (rank IC is often several times the Pearson IC), volatility used to scale
   queue imbalance and OFI instead of entering on its own, and Stoikov's nonlinear
   micro-price estimated from book transitions instead of the linear size-weighted mid,
   which here equals spread/2 × QI.
5. **Capture for weeks, not days.** Both the CV and the holdout here are dominated by a
   single volatile day, so stability claims rest on very few regimes.
6. **Add the depth book** (cut in D4) for multi-level OFI and book shape (ideas 02, 10).
7. **Value the forecast as a maker** (idea 13): a quote-skew rule with queue position
   and adverse selection, instead of a mid-to-mid taker P&L.

## What I'd change about what I did

- **Match the measurement to the hypothesis before modelling.** R1 asks "by how many
  milliseconds?", but I tested it first with a 1-second forecasting grid and 100 ms bins.
  Neither can see a 2 ms lead. R4 should have been the first test, not an afterthought.
- **Freeze the full list of analyses before touching the holdout.** I evaluated the
  holdout and then decided to add R4. That forced a second, declared look at the holdout
  period.
- **Depth over breadth.** R2 and R3 were added after R1's results. They were
  pre-registered and are informative, especially R3, but the time would have been better
  spent going deeper on R1 earlier.
- **Report stream gaps, not just process uptime.** My first data-quality summary quoted
  99.998 % uptime from process restarts. The streams were silent for longer than that
  around each seam.
- **Collector design:** a single asyncio loop on one vCPU stamps all streams. That was
  fine for a 1 s grid, and it is wrong for anything sub-second. Its failure paths are
  also weak: a persistently failing flush keeps rows in memory without bound, a failed
  final flush still logs `stop`, and a dead background task is only noticed at shutdown.
- **Build the controls into the pre-registration.** R4's local-vs-exchange comparison
  changes clock and series at once. The controls that separate them (the same trades
  on both clocks, the return-weighted receive delay) should have been declared with R4,
  not added afterwards.
- **Pair model comparisons on identical rows.** In `run_cv.py` models A and B each drop
  their own unusable rows (29 rows differ). R3 fits both on identical rows and gives the
  same answer. Other known limitations of the frozen pipeline are in DECISIONS L1.
- **Commit results as I go.** `results/` was only committed on 5 Dec.

## Notes

- **The git repository was only created on 5 Dec.** The collector ran from 30 Nov on
  code that lived only on the VPS and my laptop. Its first commit (`8d9ddf2`, 5 Dec) is
  the version running at that point and has not changed since, so the commit history
  does not show the collector's development from 30 Nov to 4 Dec. What happened in that
  period is in DECISIONS D1–D6, `logs/events.jsonl` and the data-quality report.
  Everything from the research question (R1) onwards was committed as I went.
- DECISIONS D1–D7 (collector and data choices, 30 Nov – 4 Dec) were written up on 5 Dec
  from notes, logs and shell history. R1 was committed before any modelling code; from
  R1 onwards the log was kept as I went.
- AI tools were used throughout; see `AI_USAGE.md`.
- Main references: Cont, Kukanov & Stoikov (2014); Stoikov (2018); Hasbrouck (1995);
  Alexander et al. (2020); Hoffmann, Rosenbaum & Yoshida (2013); López de Prado (2018),
  ch. 7; Gould & Bonart (2016); Cont & de Larrard (2013); Bouchaud, Bonart, Donier &
  Gould (2018). Full list with the feature rationale in DECISIONS M5.
