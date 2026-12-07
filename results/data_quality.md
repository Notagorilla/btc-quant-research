# Data-quality report

Research window: 2026-11-30 14:14:18+00:00 → 2026-12-04 14:54:00+00:00 (96.7 h).

Raw Parquet on disk: 7.05 GB (includes capture after the cutoff).

## Process events inside the window

Counts: {'connect': 14, 'start': 4, 'stop': 3, 'disconnect': 2}

Process gaps and the longest silence of each stream within ±120 s, measured on the Parquet files on disk (so a quiet stream and a failed write both show up). A disconnect stops one connection, not the process.

| time | event | conn | process_gap_s | silence_s spot bbo | silence_s spot trade | silence_s perp bbo | silence_s perp trade |
|---|---|---|---|---|---|---|---|
| 2026-12-02 06:25:53 | restart | all | 2.4 | 10.9 | 11.6 | 11.0 | 11.0 |
| 2026-12-03 06:30:05 | restart | all | 2.7 | 15.7 | 15.8 | 15.6 | 15.6 |
| 2026-12-03 06:30:43 | restart | all | 2.1 | 15.7 | 15.8 | 15.6 | 15.6 |
| 2026-12-03 12:01:46 | disconnect | um_public | 0.0 | 13.7 | 13.9 | 6.8 | 7.0 |
| 2026-12-04 14:29:55 | disconnect | um_public | 0.0 | 57.5 | 57.6 | 36.7 | 60.3 |

Process downtime from restarts: 7.2 s → process uptime 99.9979 %. Stream silences around these events are longer: they include reconnecting and waiting for the first message.

## Message rates (msg/s, per-minute windows)

| index | mean | 5% | 50% | 95% | max |
|---|---|---|---|---|---|
| spot/btcusdt@bookTicker | 334.8 | 99.0 | 252.6 | 778.2 | 1874.8 |
| spot/btcusdt@aggTrade | 28.4 | 4.7 | 17.2 | 82.9 | 1026.7 |
| um_public/btcusdt@bookTicker | 920.1 | 280.6 | 721.6 | 2129.9 | 3671.1 |
| um_market/btcusdt@aggTrade | 57.5 | 7.8 | 26.9 | 198.2 | 1252.4 |

Minutes in which any stream delivered 0 messages: 0.

Mean msg/s by UTC hour of day (busiest and quietest):

| utc_hour | spot/btcusdt@bookTicker | spot/btcusdt@aggTrade | um_public/btcusdt@bookTicker | um_market/btcusdt@aggTrade |
|---|---|---|---|---|
| 14 | 594.0 | 55.0 | 1652.0 | 123.0 |
| 22 | 170.0 | 14.0 | 488.0 | 26.0 |

## Anomalies and latency (ts_local − ts_exchange)

| venue | kind | msgs | crossed | zero_spread | dup_ids | ids_backwards | max_silence_s | lat_p50_ms_median_hour | lat_p99_ms_worst_hour | neg_latency_frac_mean |
|---|---|---|---|---|---|---|---|---|---|---|
| perp | bbo | 320802450 | 0.0 | 0.0 | 0 | 0 | 36.677 | 4.023 | 26897.369 | 0.005 |
| perp | trade | 20030600 | 0.0 | 0.0 | 0 | 0 | 60.305 | 2.754 | 1236.428 | 0.003 |
| spot | bbo | 116763351 | 0.0 | 0.0 | 0 | 0 | 57.473 | nan | nan | nan |
| spot | trade | 9921569 | 0.0 | 0.0 | 0 | 0 | 57.592 | 3.163 | 15813.957 | 0.001 |

Spot bookTicker has no exchange timestamp, so no latency can be measured for it; ordering there relies on update_id and ts_local.

## 1-second grid (pre-holdout)

Grid points: 278,386; spot quote stale > 2000 ms (dropped): 47 (0.017 %).

Share of labels exactly zero, and label std, by day:

| date | zero_5s | zero_30s | std_5s_bp | std_30s_bp |
|---|---|---|---|---|
| 2026-11-30 | 0.163 | 0.006 | 2.595 | 6.567 |
| 2026-12-01 | 0.247 | 0.01 | 2.026 | 5.298 |
| 2026-12-02 | 0.297 | 0.015 | 1.717 | 4.448 |
| 2026-12-03 | 0.074 | 0.003 | 5.993 | 14.597 |
