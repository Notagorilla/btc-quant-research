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
  cutoff of **4 Dec 15:00:00 UTC** (≈ 96.8 h). The 2-minute manual test run before
  14:14 is excluded. The collector keeps running after the cutoff; that data is not used.
- Holdout = the last 20 % of that window by time. It is not loaded by any exploration
  or CV code (the split is enforced in `btcalpha/config.py`), and is evaluated exactly
  once, as the last substantive commit.
