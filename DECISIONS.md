# DECISIONS

A running log of choices, rejected alternatives and dead ends. Newest at the bottom.

> Note on provenance: entries D1–D7 (collector and data decisions, 30 Nov – 4 Dec) were
> written up on 5 Dec from my notes, the collector logs and shell history. Entry R1 (the
> research question) was written and committed **before any modelling code existed**.
> From R1 onwards the log is kept as I go.

---

## R1 — Research question (committed before modelling)

**Question.** Does the BTCUSDT perpetual lead BTCUSDT spot on Binance, and how fast does
that lead decay with latency? (Brief §11, ideas 03 and 12.)

**What I think is true.**
1. Recent perp mid returns contain information about the *next* 5 s and 30 s of spot mid
   returns that spot's own recent history and order book do not.
2. The lead is short-lived: most of the extra information is in the last ~1 s of perp
   price action, so it should fall off steeply when perp features are delayed by tens to
   hundreds of milliseconds.

**Mechanism.** Price discovery should happen where leverage and volume live. The perp
trades far more than spot and updates its top of book ~4x as often (live capture,
30 Nov: ~810 vs ~200 bookTicker msg/s). Informed and speculative flow hits the perp first;
spot quotes are then moved by arbitrageurs and market makers who hedge across the two
books, with a lag set by their latency and by how quickly they requote.

**Test.**
- *Lead–lag, model-free:* cross-correlation of 100 ms spot and perp mid returns at lags
  from −2 s to +2 s. A perp lead shows up as correlation with perp leading at positive lag.
- *Predictive:* walk-forward, purged CV on the pre-holdout data.
  Model A = ridge on spot-only microstructure features (the baseline).
  Model B = Model A + perp features (lagged perp returns, spot–perp basis deviation,
  perp order-flow imbalance and trade flow).
  Compare out-of-sample IC and R² (vs zero) for h = 5 s and 30 s, per fold.
- *Latency decay:* recompute Model B with perp features measured at t − d for
  d ∈ {0, 10, 50, 100, 250, 500, 1000} ms and plot the gain over Model A against d.

**What would convince me I am wrong.**
- Model B's IC gain over Model A is not positive in a clear majority of folds, or is
  smaller than its fold-to-fold standard error → no usable lead at these horizons.
- The gain is roughly flat in d up to 1 s → whatever perp adds is not a fast lead-lag
  effect but slower common information (e.g. basis mean reversion), and hypothesis 2 is
  false even if hypothesis 1 holds.
- The cross-correlation peaks at zero lag or with spot leading → hypothesis 1 is false
  as a statement about price discovery, whatever the regression says.

**Literature leaned on.** Hasbrouck (1995) for the idea of price discovery shares;
Alexander et al. (2020) for derivatives leading spot in bitcoin; Cont, Kukanov & Stoikov
(2014) for the OFI feature in the baseline.

---

## D1 — Hosting: a 1 vCPU Vultr VPS in Tokyo (30 Nov)

Binance's matching engines sit in AWS Tokyo. Measured `ts_local − ts_exchange` from the
Tokyo box: median ~1–2 ms, p99 ~25–50 ms (first minutes of capture). A Sydney VPS would add
~100 ms of round trip and jitter, which matters directly for R1, which is a question
about milliseconds. Rejected: my laptop (I was travelling, it would sleep and change
networks); US regions (Binance blocks US IPs). Cost ~USD 6/month incl. backups.
Clock: `chrony` against Ubuntu's NTP pool; offset ~3 ms right after sync.

## D2 — Binance USDⓈ-M routing: perp needs two connections (30 Nov)

Binance split the futures WebSocket on 2026-03-06: `bookTicker` is only on `/public`,
`aggTrade` only on `/market`. An unrouted URL silently delivers nothing for `/market`
streams. So the collector opens three connections (spot combined; perp `/public`; perp
`/market`) and counts messages per stream every 60 s, flagging any stream at zero.
All four streams delivered from the first minute.

## D3 — Collector design choices (30 Nov)

- `ts_local` stamped immediately after `recv()`, before JSON parsing.
- Spot `bookTicker` carries no event time, so `ts_exchange` is nullable by design.
- A `session` column increments on every reconnect, so seams are identifiable in the data.
- Rows buffered in memory, flushed every 60 s to zstd Parquet via write-to-tmp + atomic
  rename. A hard crash loses ≤ 60 s; a clean stop (SIGTERM) loses nothing.
  Rejected: flushing every few seconds (tens of thousands of tiny files per day).
- Parquet writes run in a worker thread so they do not block the event loop and delay
  `ts_local` for messages queued meanwhile.
- 30 s with no message on a connection = dead; reconnect with exponential backoff.
- systemd `Restart=always`; Telegram alerts on disconnect / stale / silent stream / low
  disk / unexpected restart, plus a 2-hourly heartbeat.

## D4 — Scope cut: no depth book (30 Nov)

`@depth@100ms` with a locally maintained 10-level book is a SHOULD. R1 needs only top of
book and trades on both venues, and a correct depth book (snapshot + diff sync, sequence
validation, resync on gaps) is the riskiest piece of collector code for the least benefit
to this question. Cut, to spend the hours on validation instead.

## D5 — Finding: daily restarts from Ubuntu unattended-upgrades (4 Dec)

`systemctl status` showed the collector running only since 3 Dec 06:30 UTC. The events log
shows three clean stop/start pairs, not crashes: 2 Dec 06:25:53 (gap 2.4 s), 3 Dec
06:30:05 (2.7 s), 3 Dec 06:30:43 (2.1 s). All at ~06:25–06:30 UTC, initiated by systemd:
Ubuntu's daily unattended upgrade restarting services after patching. Total ≈ 7 s lost.
Fix: disabled `unattended-upgrades` and the apt timers for the remaining days (acceptable
security trade-off for a throwaway box). Grid points inside these seams are dropped.

## D6 — Dead end: `check_data.py` loaded everything into memory (4 Dec)

My first sanity-check script read all Parquet files into one DataFrame. After four days
(hundreds of millions of rows) it exhausted the VPS's 1 GB RAM and pushed it into swap.
The collector survived (it kept running throughout). Rewrote the script to read only
Parquet footers (row counts, `ts_local` min/max statistics). Lesson carried into the
research code: all processing of raw data is done hour by hour, never all at once.

## D7 — Data cutoff and holdout (5 Dec)

- Capture used for research: from the systemd start, 30 Nov 14:14:18 UTC, to a fixed
  cutoff of **4 Dec 14:54:00 UTC** (≈ 96.7 h). I first set 15:00, but my copy of the perp
  trade stream ends at 14:54 (a network drop interrupted the final rsync), so the cutoff
  is the last minute where all four streams are complete. Moved before any results. The 2-minute manual test run before
  14:14 is excluded. The collector keeps running after the cutoff; that data is not used.
- Holdout = the last 20 % of that window by time. It is not loaded by any exploration
  or CV code (the split is enforced in `btcalpha/config.py`), and is evaluated exactly
  once, as the last substantive commit.

---

## M1 — Validation: purged walk-forward, not shuffled K-fold (5 Dec)

Samples are 1 s apart while labels look 5 s / 30 s ahead, so consecutive labels share
4 / 29 s of the same future and are strongly autocorrelated (brief §3.4). Shuffled K-fold
would train on near-copies of test rows. Chosen: the pre-holdout period is cut into 5
contiguous blocks; blocks 2–5 are each tested once by a model trained on all earlier
blocks only (expanding window, mirrors live use). Training rows with t + h + 30 s beyond
the test start are purged, so no training label contains test-period prices.
I report per-fold IC (mean ± s.e. across the 4 folds) rather than a naive t-stat on
~250k overlapping samples, whose effective sample size is far smaller
(≈ n / h independent labels at best). Rejected: combinatorial purged CV
(López de Prado ch. 7) — better use of data, but more machinery than 15–20 h allows.

## M2 — Model details (5 Dec)

- Ridge with features standardised inside each training fold (scaler never sees test
  data) and **no intercept**: the forecast is "no move" at average conditions. A fitted
  mean return over a few days of BTC would be pure noise and costs R² vs zero.
- alpha = 10, fixed before seeing results; `alpha_check.csv` shows sensitivity. With
  ~10^5 rows and 18 standardised features, alpha in this range barely matters.
- Feature set grounded in mechanisms, not indicator mining: spread, queue imbalance,
  micro-price deviation (Stoikov 2018), past returns and 30 s realised vol, OFI
  (Cont–Kukanov–Stoikov) and signed trade flow over 1 s / 5 s. Perp block: perp
  returns, spot–perp basis deviation from its trailing 5-min mean, perp queue imbalance,
  OFI and trade flow.

## M3 — Gaps and stale quotes (5 Dec)

A grid point whose last spot quote is older than 2 s is treated as inside a data gap:
its features and any label touching it are dropped (count in `data_quality.md`).
Spot bookTicker normally updates hundreds of times a second, so a 2 s silence is
either a restart seam (D5) or an exchange hiccup, not a quiet market.

## M4 — Holdout enforced in code (5 Dec)

`btcalpha.data.load_grid("pre")` drops every row at or after the holdout start before
anything else happens, so exploration code cannot compute a label or feature from
holdout prices even by accident. Only `btcalpha/holdout.py` loads the full window, and
it refuses to run a second time once `results/holdout.json` exists.
Data-quality counts and latency percentiles (no prices or returns) are reported over
the whole window; anything built from prices is pre-holdout only.

---

## R2 — Secondary question: is *whether* spot moves easier to predict than *which way*? (Brief §11 idea 08)

**Provenance.** Added 5 Dec, **after** the R1 results (CV, latency decay, cross-correlation)
had been seen. It is a secondary question, not a replacement for R1. Written and
committed before any R2 code was run. Pre-holdout data only.

**What I think is true.**
1. At h = 5 s, whether the spot mid changes at all (y ≠ 0, ~21 % of labels are exactly 0)
   is much easier to predict than its sign given that it moves.
2. Using that — forecasting ŷ = P(move) · E[y | move] instead of E[y] directly — gives a
   small but real improvement at 5 s, and none at 30 s, where almost every label moves.

**Mechanism.** Whether the mid moves is about *activity*, which is persistent: a wide
spread (more than one tick, so any new quote inside it moves the mid), a thin queue at
the touch that one market order can clear, and recent trade intensity and volatility,
which cluster. Direction is close to a martingale; only queue imbalance and flow carry
a little information about it.

**Test.** Same purged walk-forward folds as M1, spot-only features (model A's set).
- *Move vs direction:* logistic regression for 1{y ≠ 0} on all rows, and for 1{y > 0} on
  rows with y ≠ 0. Compare out-of-sample ROC AUC per fold, h = 5 s and 30 s.
- *Does it help:* hurdle forecast ŷ = P(move) · ridge(y | y ≠ 0) versus plain ridge
  (model A). Compare IC, R²_zero and directional accuracy per fold.

**What would convince me I am wrong.**
- AUC(move) − AUC(direction) is not positive in at least 3 of 4 folds at h = 5 s.
- The hurdle model's IC gain over plain ridge is not positive in at least 3 of 4 folds,
  or is smaller than its fold-to-fold standard error → knowing *whether* does not help
  forecasting *how much*, even if it is easier to predict.

**Reading.** Gould & Bonart (2016); Huang, Lehalle & Rosenbaum (2015).

---

## R3 — Secondary question: does the validation scheme change the answer? (Brief §11 idea 14)

**Provenance.** Added 5 Dec, after the R1 results had been seen; committed before any
R3 code was run. Pre-holdout data only.

**What I think is true.** The R1 conclusion — perp features add nothing over spot-only
features at 5 s or 30 s — does not depend on my choice of validation scheme.

**Mechanism / why it might not hold.** The schemes differ in what the model is allowed
to learn from: an expanding window weights all of the past equally, a rolling window
only the most recent regime, and blocked K-fold also trains on the *future*, which
helps if the relationship drifts (e.g. the high-volatility day, 3 Dec) and flatters
it if anything leaks through the purge.

**Test.** Models A and B, h = 5 s and 30 s, under three defensible schemes:
1. *Expanding-window purged walk-forward* (the current scheme, M1).
2. *Rolling-window purged walk-forward:* train only on the single block before the
   test block.
3. *Purged, embargoed blocked K-fold:* 5 contiguous blocks, each tested by a model
   trained on all the others, with the purge and embargo applied on both sides.
Plus, as a deliberately **non-defensible** reference: shuffled 5-fold, to show how much
overlapping labels inflate the scores.

**What would convince me I am wrong.** Under any of the three defensible schemes, the
IC gain of B over A is positive in at least 4 of 5 (or 3 of 4) folds and larger than
its fold-to-fold standard error → the R1 conclusion depends on the scheme, and that is
the finding.

**Secondary prediction.** Shuffled K-fold inflates scores more at 30 s (labels share
29 s of future) than at 5 s (4 s), but only modestly, because a ridge with 12–18
features has too little capacity to memorise near-duplicate rows.

**Reading.** López de Prado (2018) ch. 7; Arnott, Harvey & Markowitz (2019).

---

## R2 — Result (5 Dec): mostly refuted

Tables: `results/zeros_*.csv`; figure: `results/zeros_auc.png`. Spot-only features,
expanding purged walk-forward, 4 folds.

| h | AUC whether it moves | AUC which way, given a move | folds with move > direction | hurdle IC gain over ridge |
|---|---|---|---|---|
| 5 s | 0.71 | 0.69 | **1 / 4** | +0.0013 ± 0.0014 (3/4 folds) |
| 30 s | 0.72 | 0.56 | 4 / 4 | ≈ 0 (1/4 folds) |

- **Hypothesis 1 is refuted at 5 s** by the rule written down beforehand. In folds 1–3
  the *direction* of a move is easier to predict (AUC 0.71–0.76) than *whether* it moves
  (0.64–0.67). Only fold 4 — 3 Dec, the high-volatility day, when 98 % of 5 s windows
  moved — reverses it (0.89 vs 0.57), and that one fold carries the mean.
  My best guess why: when the spot mid does move, it moves towards the thin side of the
  book, so queue imbalance and micro-price say a lot about the sign; whether *any*
  quote change happens in the next 5 s depends on order arrivals the book does not show.
- At 30 s, "whether" beats "which way" in every fold, but this is nearly empty: only
  ~1 % of 30 s labels are zero, so knowing whether a move happens is worth almost nothing.
- **Hypothesis 2 is refuted** (narrowly): the hurdle gain at 5 s is positive in 3 of 4
  folds but smaller than its fold-to-fold standard error. At 30 s there is no gain, as
  predicted. P(move) itself is well calibrated (decile plot in `zeros_auc.png`).

## R3 — Result (5 Dec): the R1 conclusion does not depend on the scheme

Tables: `results/schemes_*.csv`; figure: `results/schemes.png`. Models A and B fitted on
identical rows (both feature sets present) so the B − A gain is paired fold by fold.

| h | scheme | IC(B) − IC(A), fold mean ± s.e. | folds positive | pooled IC A / B |
|---|---|---|---|---|
| 5 s | expanding | +0.002 ± 0.013 | 3/4 | 0.118 / 0.088 |
| 5 s | rolling | +0.007 ± 0.008 | 3/4 | 0.100 / 0.083 |
| 5 s | blocked K-fold | +0.001 ± 0.010 | 4/5 | 0.122 / 0.096 |
| 5 s | *shuffled (invalid)* | *+0.004 ± 0.001* | *5/5* | *0.132 / 0.137* |
| 30 s | expanding | −0.005 ± 0.016 | 3/4 | 0.055 / 0.015 |
| 30 s | rolling | +0.002 ± 0.010 | 3/4 | 0.024 / −0.007 |
| 30 s | blocked K-fold | −0.006 ± 0.012 | 4/5 | 0.051 / 0.016 |
| 30 s | *shuffled (invalid)* | *−0.000 ± 0.003* | *3/5* | *0.079 / 0.079* |

- **Prediction holds.** Under none of the three defensible schemes is the gain both
  positive in (nearly) all folds and larger than its standard error. Pooled over all
  out-of-sample rows, B is *worse* than A under every defensible scheme.
- **Secondary prediction holds.** Shuffled K-fold inflates model A's pooled IC by +12 %
  at 5 s (0.118 → 0.132) and +45 % at 30 s (0.055 → 0.079): more at the longer horizon,
  where labels overlap more.
- **The invalid scheme would have flipped R1.** Under shuffled K-fold, B beats A in 5/5
  folds with a standard error ten times smaller than under any honest scheme — a
  "significant" perp lead. Two things produce it: the fold-to-fold s.e. is meaningless
  when every fold is a random mix of the same hours, and the 3 Dec regime is in every
  training set, so the model never has to forecast a regime it has not seen.

**Observed after the fact, not tested (do not read as a result).** Fold by fold, B is
slightly better than A in the three calm blocks (by ~0.01–0.02 IC at 5 s) and much worse
in the 3 Dec block (0.037 vs 0.075), under every time-ordered scheme. The pooled IC is
dominated by that block because its returns are 2–3× larger. So "perp adds nothing" may
really be "perp adds a little in calm markets and its coefficients break in a volatility
regime the model was not trained on". Testing that properly needs more days than I have;
it goes into "what I would do with another week".

---

## D8 — Robustness: is "spot moves first" a collector artefact? (5 Dec)

**Why.** The R1 cross-correlation peaked at 0 lag, with slightly *more* correlation on the
spot-first side (−100 ms: 0.211) than on the perp-first side (+100 ms: 0.183). Written
after seeing that: in busy hours the perp stream (~900 msg/s, 3–4× spot) can queue up in
my 1-vCPU collector, so perp messages get stamped late in `ts_local`. That alone shifts
perp *later* on my clock and can manufacture an apparent spot lead.

**Check.** Re-ran the cross-correlation on "clean" hours only: hours whose perp bookTicker
receive latency (`ts_local − ts_exchange`) had p99 < 100 ms (threshold chosen before
running). 34 of 78 pre-holdout hours qualify (median p99 56 ms, vs 319 ms in the rest).

| hours | corr at 0 | +100 ms (perp first) | −100 ms (spot first) | asymmetry |
|---|---|---|---|---|
| all | 0.568 | 0.183 | 0.211 | −0.028 |
| clean (p99 < 100 ms) | 0.669 | 0.201 | 0.197 | +0.005 |

**Reading.** In clean hours the spot-first asymmetry disappears (and the contemporaneous
correlation rises, as expected if timestamps are less smeared). So the apparent spot lead
is at least partly measurement, and the honest statement is: **at 100 ms resolution, on my
clock, neither venue measurably leads** — not "spot leads".

**Caveat — confounded, not proven.** Clean hours are also quiet hours: half the perp
message rate of the others (≈ 510 vs 1030 msg/s), and across hours log message rate and
log p99 latency correlate at 0.73. I cannot tell from this alone whether the asymmetry
vanished because the timestamps got better or because the market was calmer. Load is
not the whole story either: 1 Dec 22:00 UTC, one of the quietest hours (1.6 M perp
messages), has a perp p99 latency of 1.5 s, so some latency spikes are network or host
stalls unrelated to message rate. A cleaner
test would measure perp on its exchange clock (allowed for a descriptive lead-lag
measurement, though never for a feature, §3.3), but spot bookTicker has no exchange
timestamp, so both legs cannot be put on the same clock. Left as future work; also a
reason to run the collector on a bigger box next time.

---

## H1 — Holdout, evaluated once (5 Dec)

`python -m btcalpha.holdout`, run once on the final models (A and B, delay 0, alpha 10,
trained on all pre-holdout rows). Output: `results/holdout.json`. Holdout = last 20 % of
the window, 3 Dec 19:34 → 4 Dec 14:54 UTC, ≈ 69.5k grid points per horizon.

| h | model | R²_zero | IC | rank IC | RMSE (bp) | dir. acc. at θ |
|---|---|---|---|---|---|---|
| 5 s | A spot only | +0.0101 | 0.100 | 0.123 | 5.73 | 0.564 (θ = 1 bp) |
| 5 s | B spot + perp | +0.0108 | 0.104 | 0.130 | 5.73 | 0.565 (θ = 1 bp) |
| 30 s | A spot only | +0.0036 | 0.062 | 0.031 | 14.42 | 0.517 (θ = 5 bp) |
| 30 s | B spot + perp | +0.0032 | 0.058 | 0.031 | 14.43 | 0.516 (θ = 5 bp) |

**Reading.**
- Both models keep a **positive R² against zero at both horizons** out of sample. The
  baseline signal is real, and smaller than the CV fold means (5 s IC 0.10 vs 0.20 per
  fold; close to the pooled CV IC of 0.12).
- **R1 is unchanged:** B − A is +0.004 IC at 5 s and −0.004 at 30 s, far inside the
  fold-to-fold spread seen in CV (s.e. ≈ 0.013–0.016). No usable perp lead.
- The holdout is a different market from most of the training data: only 1.8 % of 5 s
  labels are zero (21 % in CV) and the 5 s RMSE is 5.7 bp (3.7 bp in CV). It resembles
  the 3 Dec block, where CV fold 4 also had the lowest IC.
- This does not support the post-hoc observation in R3 that perp coefficients "break"
  in high volatility: here, in a high-volatility period, B is marginally *better* than A.
  One holdout period cannot settle it either way.
- A single holdout gives one number per cell, with no error bar of its own. I did not
  re-run it, slice it, or look at it beyond this table.

---

## R4 — Does the perp lead spot at millisecond resolution? (5–6 Dec, **after the holdout**)

**Provenance — read first.** Added on 6 Dec, **after** the single holdout evaluation (H1),
so the holdout is no longer my last substantive commit; README says so. This is a
*descriptive* measurement, not a model: nothing here is used to pick features or
models, and models A and B are not changed or re-evaluated. Measured first on
pre-holdout raw ticks (30 Nov 14:14 → 3 Dec 19:34 UTC), then once on the holdout period
as a pre-declared out-of-sample check (below). Written and committed before any R4 code
was run on real data.

**Why.** R1's tools cannot see a lead shorter than ~100 ms. The cross-correlation used
100 ms bins and peaked in the 0 bin; the predictive test samples once a second, by which
time spot has already caught up with any sub-100 ms perp move. So "B adds nothing over A"
is partly built into the 1 s grid, and R1's own question — *by how many milliseconds?* —
is unanswered.

**What I think is true.**
1. On raw ticks at 1 ms resolution, the perp leads spot by a few to a few tens of
   milliseconds: the cross-correlation of 1 ms returns peaks at a small positive lag
   (perp first), and there is more correlation on the perp-first side than on the
   spot-first side within ±50 ms.
2. This holds on the **exchange clock** too — trade prices timestamped by Binance's own
   trade time T on both venues — which removes my collector's receive latency (D8) from
   the measurement.
3. The lead is larger in high-volatility hours (brief idea 03: "does the lead vary with
   volatility?").

**Mechanism.** As R1: informed and leveraged flow hits the perp first; spot is moved by
arbitrageurs whose reaction time is milliseconds, not seconds.

**Test.**
- *Local clock, mid quotes:* last spot and perp mid received at or before each 1 ms grid
  point; 1 ms log returns; cross-correlation corr(r_spot(t+k), r_perp(t)) for
  k ∈ [−500, +500] ms, computed hour by hour (FFT) and pooled.
- *Exchange clock, trades:* the same with last trade price, indexed by Binance trade
  time T (ms resolution; trades in the same millisecond count as simultaneous).
- *Asymmetry per hour:* A = Σ_{k=1..50 ms} corr_k − Σ_{k=−50..−1 ms} corr_k
  (> 0 = perp first). Hours are the unit of uncertainty: mean ± s.e. across hours,
  overall and split by (a) spot realised-volatility tercile of the hour and (b) D8 clean
  vs busy hours (perp p99 receive latency < 100 ms).

**What would convince me I am wrong.**
- On the exchange clock, mean A across hours is ≤ 0 or within 2 s.e. of 0, or the pooled
  peak is at k ≤ 0 → no perp lead even at 1 ms; R1's refutation stands at every
  resolution I can measure.
- A > 0 on the local clock but not on the exchange clock → the local-clock lead is my
  collector, not the market.
- A is not larger in the top volatility tercile than in the bottom one (difference
  within 2 s.e.) → hypothesis 3 is false.

**Out-of-sample confirmation on the holdout period — a second, pre-declared look at the
holdout.** After the pre-holdout run, and without changing any code, setting or
threshold in between, the same measurement is run **once** on the holdout period
(3 Dec 19:34 → 4 Dec 14:54 UTC, ≈ 19 hours): `python -m btcalpha.leadlag_ms --holdout`,
which refuses to run twice. This is the second time the holdout is touched; the first
(H1, models A and B) is not changed or re-run. It is for a new, descriptive question
and is declared here before either run. Only hypotheses 1–2 are checked there (too few
hours, mostly one volatility regime, for hypothesis 3).
- *Confirmed* if, on the exchange clock, the holdout's mean hourly asymmetry has the
  same sign as the pre-holdout one and is more than 2 s.e. from 0, and the pooled peak
  lag is on the same side of 0.
- *Not confirmed* otherwise, and the pre-holdout result is then reported as not
  replicated.

**Limits stated in advance.** 1 ms is the exchange's timestamp resolution, so a lead below
~1–2 ms is invisible. Spot and futures run on different matching engines whose clocks
may differ by a few ms; a constant offset would shift the whole curve. Trade prices
bounce between bid and ask, which adds noise but should not create a lead.

**Reading.** Hoffmann, Rosenbaum & Yoshida (2013) give the formal lead-lag estimator for
asynchronous data; the 1 ms grid with last-value sampling is a simpler approximation of
it. Alexander et al. (2020); Hasbrouck (1995).

## R4 — Result (6 Dec): the perp leads spot by ~2 ms on the exchange clock; replicated on the holdout period

Tables: `results/leadlag_ms*_summary.csv`, `*_hourly.csv`, `*_pooled.csv`; figures
`results/leadlag_ms.png` (pre-holdout), `results/leadlag_ms_holdout.png`. Asymmetry
A = Σcorr(k = 1..50 ms) − Σcorr(k = −50..−1 ms), mean ± s.e. over hours.

| clock | period | hours | A, mean ± s.e. | hours with A > 0 | pooled peak lag |
|---|---|---|---|---|---|
| exchange (trade time T) | pre-holdout | 78 | **+0.207 ± 0.012** | 76/78 | **+2 ms** |
| exchange (trade time T) | holdout | 20 | **+0.223 ± 0.018** | 20/20 | **+2 ms** |
| local (receive time) | pre-holdout | 78 | −0.068 ± 0.014 | 24/78 | +2 ms |
| local (receive time) | holdout | 20 | −0.103 ± 0.017 | 1/20 | +1 ms |

- **Hypotheses 1–2 hold, and the pre-declared holdout check confirms them.** On Binance's
  own clock, correlation of 1 ms returns is sharply peaked at +1/+2 ms (perp first):
  pre-holdout 0.043 / 0.049 at +1 / +2 ms vs 0.019 at 0 and 0.014 at −1 ms. Same sign,
  > 2 s.e. and the same peak on the holdout period, as required.
- **Hypothesis 3 is refuted.** Exchange-clock A in the top vs bottom volatility tercile:
  0.211 vs 0.182, a difference of 0.03 with s.e. ≈ 0.03. No evidence the lead grows
  with volatility.
- **On my own receive clock the order flips.** Local-clock A is negative, most of all in
  busy hours (−0.102 vs −0.024 in D8-clean hours) and in high-volatility hours (−0.141).
  This is what D8 suspected: the perp stream, 3–4× heavier, is received and stamped
  later and more erratically than spot, which smears the perp series and moves it
  later on my clock. **What my box sees is not the market's order of events** — the
  exchange clock settles the D8 confound that the hour split could not.
  *[This reading is partly wrong; see E1: the flip comes with switching from trades to
  quotes, not from switching clocks.]*
- **Limit (as declared): a ~2 ms lead is the same size as a possible offset between the
  spot and futures matching engines' clocks,** and the exchange stamps whole ms, so I
  cannot rule out that part of it is clock offset. *Post-hoc, not tested:* the
  local-clock curve, which is a single clock and biased *against* the perp, still peaks
  at +1–2 ms, which is hard to explain by an engine-clock offset alone.

**What this does to R1.** Both are true: the perp does lead, and R1's refutation stands.
The lead is ~2 ms, so it is invisible in 100 ms bins and gone long before the next
1-second grid point; and it is shorter than my own receive latency (median 3–5 ms, p99
tens to hundreds of ms), so nobody on my box could trade it. That is why model B adds
nothing at 5 s and 30 s and why the latency-decay curve (R1) is flat from 0 ms: by the
time any feature is measured, the lead is already over.

---

## E1 — External review (7 Dec): corrections, and one post-hoc control for R4

An independent review of the repository (ChatGPT, see AI_USAGE.md) raised the points
below. Models A and B are frozen since H1, so anything that would change them is
quantified and documented rather than changed.

**R4: the comparison changed two things at once.** The local curve used *mid quotes* and
the exchange curve used *trade prices*, so the difference between them could come from
the clock or from the series. Post-hoc control, pre-holdout only (the holdout check was
not re-run): the **same trades** indexed by my receive time (`local_trades`).

| series | clock | A, mean ± s.e. (78 h) | hours A > 0 | pooled peak |
|---|---|---|---|---|
| trades | exchange (T) | +0.207 ± 0.012 | 76/78 | +2 ms |
| trades | local receive | **+0.322 ± 0.014** | **78/78** | +2 ms |
| mid quotes | local receive | −0.068 ± 0.014 | 24/78 | +2 ms |

- *[The latency argument in this bullet is wrong; see E2.]*
- **The perp-first lead in trades does not depend on the clock.** On a single clock (my
  box), the engine-clock offset I flagged as R4's main limit cannot act. The receive
  latency of the two trade streams differs by ~0.4 ms at the median (spot 3.2 ms,
  perp 2.75 ms), too little to manufacture a 2–4 ms peak. A clock offset therefore no
  longer looks like a plausible explanation of the whole lead, though the residual
  latency difference is a (small) bias in the perp's favour on the local clock.
- **My R4 reading of the local-clock flip was wrong.** The order flips when I switch
  from trades to *quotes*, not when I switch clocks. Two explanations remain and I cannot
  separate them: the perp bookTicker arrives on its own heavy connection (~920 msg/s),
  so its receive latency is largest in busy hours (local-quote A −0.102 busy vs −0.024
  clean); or quote updates and trades genuinely move in a different order (e.g. spot
  quotes repricing before aggressive orders arrive).
- *[Restated again in E2.]*
- **Restated claim:** *returns of perp trades lead returns of spot trades by ~2 ms, on
  Binance's trade timestamps and on my own receive clock; for mid quotes on my receive
  clock the order is reversed, for reasons I cannot yet separate.*

**Corrections to earlier entries.**
- *M3 overstated the gap rule.* Labels are dropped when the spot quote is stale at t or
  at t + h; a label whose window crosses a gap with fresh end points is kept. This
  affects 4 of 278,311 5 s labels and 103 of 278,264 30 s labels (0.04 %). Perp features
  are not freshness-checked separately. Empirically no row used by model B has a perp
  quote older than 2 s (spot and perp gaps coincide, one process), but the code does not
  guarantee it.
- *A and B were not row-paired in `run_cv.py`* (each model filters its own usable rows,
  and folds are cut from each set's time range). They differ by 29 of ~278k rows at every
  delay (30 at 1000 ms). R3 fits both on identical rows and reproduces the same gain
  (+0.0018 ± 0.0134 at 5 s), so the R1 conclusion is unaffected.
- *The break-even curve picks its top-10/20/50 % thresholds from the whole test period's
  forecasts*, a look-ahead in the trading rule. The headline (break-even cost below 1 bp)
  rests on the "trade every forecast" line, which has no threshold. The filtered lines
  are an ex-post magnitude, not a tradable rule.
- *Hourly data-quality stats are per raw partition.* A file is filed under the hour of
  its first message, so hourly p99 and silences are attributed to partitions, not exact
  clock hours. The cutoff hour's partition includes up to ~6 min after the 14:54 cutoff
  in the message totals (≈ 0.1 %).
- *"The holdout's prices are not even in memory"* (`data.py`) was not true: the file was
  read whole and then filtered. It now filters while reading (Parquet predicate
  pushdown). All CV results are byte-identical.
- *Sample data was not in git:* the `data/` ignore rule also matched `sample/data/`. It is
  now anchored to the root, and the sample pipeline was verified from a clean clone.
- *Collector failure paths* (not changed, since this is the code that ran): a persistently
  failing flush keeps rows in memory without bound, a failed final flush still logs
  `stop`, and a background task that dies is only noticed at shutdown. Listed under
  "what I'd change".

## E2 — Second review round (7 Dec): what the receive path does to R4's curve

Three further points on E1, all accepted.

**1. E1's latency argument did not hold.** The ~0.4 ms came from stream-level medians of
ts_local − E (event time, `build_grid.dq_stats`), while R4 uses trade time T, and a
difference of two medians says nothing about the trades that drive a correlation peak.
Post-hoc check, pre-holdout only (`btcalpha/latency_t.py`, `results/latency_t*.csv`):

| measure | spot | perp | spot − perp |
|---|---|---|---|
| ts_local − T, price-change trades, median | 4.2 ms | 5.0 ms | |
| per trade, matched pairs (nearest perp price change within ±10 ms on T), per-hour median of d_spot − d_perp | | | −2.7 ms (78/78 hours < 0) |
| **return-weighted delay** (cross-correlation of the same trades' 1 ms returns, ts_local vs T; median lag of the positive mass), per-hour median | 6 ms | 6 ms | **+1 ms** (mean +1.8; 46/78 hours > 0, 11 < 0) |
| same, pooled over hours | 4 ms | 5 ms | −1 ms |

- Counted per trade, perp trades reach my box *later* than the spot trades they pair
  with. Weighted by returns, which is what R4's correlation sees, spot's price moves
  arrive later in most hours: my receive path shifts the local curve towards "perp first"
  by about 1 ms in a typical hour, with a wide spread. The two weightings disagree in
  sign, which is exactly why stream medians could not settle this.
- The hourly shift correlates with how much larger the local-trade asymmetry is than the
  exchange-clock one (Spearman 0.41 across 78 hours; local − exchange asymmetry +0.12
  on average). So part of the stronger local result is my receive path.
- **Consequence:** the local-clock replication is not a clean, independent confirmation.
  It agrees in direction, and its biases (network and collector) are of a different kind
  from the exchange clock's (engine clock offset), which adds some evidence. But the
  size of the lead can be read only on T, where the engine-offset caveat from R4 stands.

**2. Peaks and cumulative asymmetry were conflated.** For mid quotes on the local clock,
the pooled peak is still at +2 ms (median hourly peak +1 ms); what is negative is the
cumulative asymmetry over ±50 ms (−0.068). "The order is reversed" read as if the peak
moved to negative lags. Local trades: pooled peak +2 ms, median hourly peak +3 ms.
Volatility: on the exchange clock the asymmetry shows no clear volatility dependence
(terciles +0.18, +0.23, +0.21); local quotes do depend on it (−0.03, −0.04, −0.14) and
local trades are lower in the high-volatility tercile (+0.34, +0.35, +0.27).

**3. "Same trades" was not enforced at the window level.** R4 cuts each hour on each
clock separately, so a trade can fall in different hours on T and on ts_local. Measured:
0 of 6.9 M spot trades and 62 of 13.3 M perp trades (5 × 10⁻⁶). Negligible here; a next
version should fix the trade ids first and build both grids from them.

**Restated claim:** *the cross-correlation of perp and spot trade returns peaks at
+2 ms, in the perp-leading direction, on both timestamp conventions (Binance trade time
and my receive time); on my receive clock part of the asymmetry comes from my receive
path. For mid quotes on my receive clock the peak is also at small positive lags, but
the cumulative asymmetry over ±50 ms is negative.*
