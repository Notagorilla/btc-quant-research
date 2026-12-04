#!/usr/bin/env python3
"""
Live collector: Binance BTCUSDT spot + USD-M perpetual, bookTicker + aggTrade.

- Every record gets ts_local (us, UTC) stamped right after recv, BEFORE parsing.
- ts_exchange is nullable: spot bookTicker carries no event time at all.
- Rows are buffered in memory and flushed to typed, zstd-compressed Parquet every
  FLUSH_SECONDS, partitioned as data/<venue>/<kind>/<YYYY-MM-DD>/<HH>/<file>.parquet.
  Files are written to *.tmp and renamed, so a crash never leaves a half-written file.
- Connection events (connect / disconnect / stale) go to logs/events.jsonl: this is the
  raw material for the gap analysis in the data-quality report.
- Per-stream message counts are logged every STATS_SECONDS; a stream with zero
  messages is flagged SILENT (Binance can route a subscription nowhere without error).

USD-M futures routing (Binance change of 2026-03-06): bookTicker lives on /public,
aggTrade on /market. An unrouted URL silently delivers nothing for /market streams.

Optional Telegram alerts: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the
environment (never in the repo). Alerts on start/stop, disconnects, stale or silent
streams and low disk, plus a heartbeat summary every HEARTBEAT_SECONDS.
Test with:  python collector/collector.py --test-telegram
"""
import asyncio
import json
import logging
import os
import shutil
import signal
import sys
import time
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyarrow as pa
import pyarrow.parquet as pq
import websockets

# ---------------------------------------------------------------- config
SYMBOL = "btcusdt"
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
LOG_DIR = Path(os.environ.get("LOG_DIR", "logs"))
FLUSH_SECONDS = 60     # max data lost on a hard crash
STATS_SECONDS = 60
STALE_SECONDS = 30     # no message for this long -> treat connection as dead, reconnect
MAX_BACKOFF = 30
HEARTBEAT_SECONDS = 2 * 3600   # "all good" summary to Telegram
ALERT_COOLDOWN = 600           # at most one alert per key per 10 min
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID")

# (connection name, venue, url)
CONNECTIONS = [
    ("spot", "binance_spot",
     f"wss://stream.binance.com:9443/stream?streams={SYMBOL}@bookTicker/{SYMBOL}@aggTrade"),
    ("um_public", "binance_um",
     f"wss://fstream.binance.com/public/stream?streams={SYMBOL}@bookTicker"),
    ("um_market", "binance_um",
     f"wss://fstream.binance.com/market/stream?streams={SYMBOL}@aggTrade"),
]

# ---------------------------------------------------------------- schemas
SCHEMAS = {
    "bbo": pa.schema([
        pa.field("ts_local", pa.int64(), nullable=False),
        pa.field("ts_exchange", pa.int64()),   # event time E; null for spot
        pa.field("ts_transact", pa.int64()),   # transaction time T; perp only
        pa.field("symbol", pa.string()),
        pa.field("venue", pa.string()),
        pa.field("update_id", pa.int64()),
        pa.field("bid_px", pa.float64()),
        pa.field("bid_qty", pa.float64()),
        pa.field("ask_px", pa.float64()),
        pa.field("ask_qty", pa.float64()),
        pa.field("session", pa.int64()),       # increments on every reconnect
    ]),
    "trade": pa.schema([
        pa.field("ts_local", pa.int64(), nullable=False),
        pa.field("ts_exchange", pa.int64()),   # event time E
        pa.field("ts_trade", pa.int64()),      # trade time T
        pa.field("symbol", pa.string()),
        pa.field("venue", pa.string()),
        pa.field("agg_id", pa.int64()),
        pa.field("first_id", pa.int64()),
        pa.field("last_id", pa.int64()),
        pa.field("price", pa.float64()),
        pa.field("qty", pa.float64()),
        pa.field("is_buyer_maker", pa.bool_()),
        pa.field("session", pa.int64()),
    ]),
}


def now_us() -> int:
    return time.time_ns() // 1000


def send_telegram(text: str) -> None:
    """Blocking send; called from a worker thread. No-op if not configured."""
    if not (TG_TOKEN and TG_CHAT):
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    body = urllib.parse.urlencode({"chat_id": TG_CHAT, "text": text}).encode()
    urllib.request.urlopen(url, data=body, timeout=10).read()


def ms_to_us(v):
    return None if v is None else int(v) * 1000


def parse(venue: str, stream: str, d: dict, ts_local: int, session: int):
    """Turn one Binance payload into (kind, row). Raises on malformed input."""
    if stream.endswith("@bookTicker"):
        return "bbo", {
            "ts_local": ts_local,
            "ts_exchange": ms_to_us(d.get("E")),
            "ts_transact": ms_to_us(d.get("T")),
            "symbol": d["s"],
            "venue": venue,
            "update_id": int(d["u"]),
            "bid_px": float(d["b"]),
            "bid_qty": float(d["B"]),
            "ask_px": float(d["a"]),
            "ask_qty": float(d["A"]),
            "session": session,
        }
    if stream.endswith("@aggTrade"):
        return "trade", {
            "ts_local": ts_local,
            "ts_exchange": ms_to_us(d.get("E")),
            "ts_trade": ms_to_us(d.get("T")),
            "symbol": d["s"],
            "venue": venue,
            "agg_id": int(d["a"]),
            "first_id": int(d["f"]) if "f" in d else None,
            "last_id": int(d["l"]) if "l" in d else None,
            "price": float(d["p"]),
            "qty": float(d["q"]),
            "is_buyer_maker": bool(d["m"]),
            "session": session,
        }
    raise ValueError(f"unknown stream {stream}")


class Collector:
    def __init__(self):
        self.buffers = defaultdict(list)   # (venue, kind) -> rows
        self.counts = defaultdict(int)     # "conn/stream" -> msgs since last stats
        self.parse_errors = 0
        self.stop_event = asyncio.Event()
        self.hb_counts = defaultdict(int)  # msgs since last heartbeat
        self.hb_events = defaultdict(int)  # disconnects / stales since last heartbeat
        self.last_alert = {}               # alert key -> time last sent
        self._send_tasks = set()
        self.expected = [
            f"{name}/{s}"
            for name, _, url in CONNECTIONS
            for s in parse_qs(urlparse(url).query)["streams"][0].split("/")
        ]
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        LOG_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ logging
    def event(self, kind: str, **kw):
        rec = {"ts_local": now_us(), "event": kind, **kw}
        with open(LOG_DIR / "events.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        logging.info("%s %s", kind, kw)
        if kind in ("disconnect", "stale"):
            self.hb_events[kind] += 1
            self.alert(f"{kind}:{kw.get('conn')}", f"⚠️ {kind} on {kw.get('conn')}: "
                       f"{kw.get('error') or kw.get('note', '')} (auto-reconnecting)")

    # ------------------------------------------------------------ telegram
    def notify(self, text: str):
        """Fire-and-forget Telegram message; failures are logged, never raised."""
        async def _go():
            try:
                await asyncio.to_thread(send_telegram, f"[raven-collector] {text}")
            except Exception as e:
                logging.warning("telegram send failed: %r", e)
        task = asyncio.get_running_loop().create_task(_go())
        self._send_tasks.add(task)
        task.add_done_callback(self._send_tasks.discard)

    def alert(self, key: str, text: str):
        """Rate-limited alert: at most one per key per ALERT_COOLDOWN seconds."""
        now = time.monotonic()
        if now - self.last_alert.get(key, -1e9) >= ALERT_COOLDOWN:
            self.last_alert[key] = now
            self.notify(text)

    async def heartbeat(self):
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=HEARTBEAT_SECONDS)
                return
            except asyncio.TimeoutError:
                pass
            counts, self.hb_counts = self.hb_counts, defaultdict(int)
            events, self.hb_events = self.hb_events, defaultdict(int)
            hours = HEARTBEAT_SECONDS / 3600
            lines = [f"{s}: {counts.get(s, 0) / HEARTBEAT_SECONDS:.0f} msg/s"
                     for s in self.expected]
            free_gb = shutil.disk_usage(DATA_DIR).free / 1e9
            ok = all(counts.get(s, 0) > 0 for s in self.expected)
            self.notify(f"{'✅' if ok else '❌'} last {hours:.0f}h\n" + "\n".join(lines)
                        + f"\ndisconnects {events['disconnect']}, stales {events['stale']}"
                        + f"\nparse errors {self.parse_errors}, disk free {free_gb:.1f} GB")

    # ------------------------------------------------------------ websocket
    async def run_connection(self, name: str, venue: str, url: str):
        session = 0
        backoff = 1
        while not self.stop_event.is_set():
            session += 1
            try:
                async with websockets.connect(
                    url, ping_interval=20, ping_timeout=20,
                    open_timeout=10, max_size=2**20,
                ) as ws:
                    self.event("connect", conn=name, session=session)
                    backoff = 1
                    while not self.stop_event.is_set():
                        raw = await asyncio.wait_for(ws.recv(), timeout=STALE_SECONDS)
                        ts_local = now_us()          # stamp before parsing
                        msg = json.loads(raw)
                        stream, d = msg.get("stream"), msg.get("data")
                        if stream is None or d is None:
                            continue                 # control / ack messages
                        try:
                            kind, row = parse(venue, stream, d, ts_local, session)
                        except Exception as e:
                            self.parse_errors += 1
                            if self.parse_errors <= 20:
                                logging.warning("parse error %r on %s", e, raw[:300])
                            continue
                        self.buffers[(venue, kind)].append(row)
                        self.counts[f"{name}/{stream}"] += 1
            except asyncio.TimeoutError:
                self.event("stale", conn=name, session=session,
                           note=f"no message for {STALE_SECONDS}s")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.event("disconnect", conn=name, session=session, error=repr(e)[:300])
            if self.stop_event.is_set():
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)

    # ------------------------------------------------------------ storage
    @staticmethod
    def write_parquet(venue: str, kind: str, rows: list):
        first = rows[0]["ts_local"]
        dt = datetime.fromtimestamp(first / 1e6, tz=timezone.utc)
        part = DATA_DIR / venue / kind / f"{dt:%Y-%m-%d}" / f"{dt:%H}"
        part.mkdir(parents=True, exist_ok=True)
        name = f"{first}-{uuid.uuid4().hex[:8]}.parquet"
        tmp = part / (name + ".tmp")
        table = pa.Table.from_pylist(rows, schema=SCHEMAS[kind])
        pq.write_table(table, tmp, compression="zstd")
        os.replace(tmp, part / name)        # atomic rename

    async def flush_all(self):
        snapshot, self.buffers = self.buffers, defaultdict(list)
        for (venue, kind), rows in snapshot.items():
            if not rows:
                continue
            try:
                await asyncio.to_thread(self.write_parquet, venue, kind, rows)
            except Exception as e:
                logging.error("flush failed for %s/%s: %r (rows kept)", venue, kind, e)
                self.buffers[(venue, kind)][:0] = rows   # retry next flush

    async def flusher(self):
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=FLUSH_SECONDS)
            except asyncio.TimeoutError:
                pass
            await self.flush_all()

    # ------------------------------------------------------------ monitoring
    async def stats(self):
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=STATS_SECONDS)
            except asyncio.TimeoutError:
                pass
            counts, self.counts = self.counts, defaultdict(int)
            for s, n in counts.items():
                self.hb_counts[s] += n
            free_gb = shutil.disk_usage(DATA_DIR).free / 1e9
            silent = [s for s in self.expected if counts.get(s, 0) == 0]
            rec = {"ts_local": now_us(), "window_s": STATS_SECONDS,
                   "counts": {s: counts.get(s, 0) for s in self.expected},
                   "parse_errors": self.parse_errors, "disk_free_gb": round(free_gb, 2)}
            with open(LOG_DIR / "stats.jsonl", "a") as f:
                f.write(json.dumps(rec) + "\n")
            logging.info("msgs/%ds %s | disk free %.1f GB",
                         STATS_SECONDS, rec["counts"], free_gb)
            for s in silent:
                logging.warning("SILENT stream: %s delivered 0 messages", s)
                self.alert(f"silent:{s}", f"🔇 SILENT: {s} delivered 0 msgs "
                           f"in the last {STATS_SECONDS}s")
            if free_gb < 2:
                logging.warning("LOW DISK: %.1f GB free", free_gb)
                self.alert("disk", f"💾 LOW DISK: {free_gb:.1f} GB free")

    # ------------------------------------------------------------ lifecycle
    async def run(self):
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop_event.set)
        self.event("start", connections=[c[0] for c in CONNECTIONS])
        # a start message you did not trigger yourself means the process crashed
        # and systemd restarted it
        self.notify("▶️ started")
        conn_tasks = [asyncio.create_task(self.run_connection(*c)) for c in CONNECTIONS]
        bg_tasks = [asyncio.create_task(self.flusher()), asyncio.create_task(self.stats()),
                    asyncio.create_task(self.heartbeat())]
        await self.stop_event.wait()
        for t in conn_tasks:
            t.cancel()
        await asyncio.gather(*conn_tasks, return_exceptions=True)
        await asyncio.gather(*bg_tasks, return_exceptions=True)
        await self.flush_all()               # final flush: nothing left in memory
        self.event("stop")
        self.notify("⏹ stopped")
        await asyncio.gather(*self._send_tasks, return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if "--test-telegram" in sys.argv:
        if not (TG_TOKEN and TG_CHAT):
            sys.exit("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
        send_telegram("[raven-collector] test message ✅")
        print("sent")
        sys.exit(0)
    asyncio.run(Collector().run())
