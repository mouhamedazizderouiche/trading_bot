"""Read-only MT5 completed-candle bridge for XAUUSD.

Pulls only closed/completed OHLCV bars (starting from bar index 1, skipping the
live forming bar 0) from the local MetaTrader 5 terminal and posts them to the
backend `/api/v1/market-data/candles/ingest` endpoint using the same security
controls as `mt5_quote_bridge.py` (constant-time bridge token, no redirects,
HTTPS required for non-loopback hosts, Decimal string encoding).
"""

import ipaddress
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import MetaTrader5 as mt5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("mt5_candle_bridge")


class RejectRedirectHandler(HTTPRedirectHandler):
    """Prevent authenticated bridge requests from following redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urlopen(request, timeout=10):
    """Open a bridge request with HTTP redirects explicitly disabled."""
    opener = build_opener(RejectRedirectHandler())
    return opener.open(request, timeout=timeout)


API_URL = os.getenv(
    "MT5_CANDLE_API_URL",
    "http://127.0.0.1:8000/api/v1/market-data/candles/ingest",
)
TOKEN = os.getenv("MT5_BRIDGE_TOKEN")
SYMBOL = os.getenv("MT5_SYMBOL", "XAUUSD.s")
INSTRUMENT = os.getenv("MT5_INSTRUMENT", "XAUUSD")
SOURCE = os.getenv("MT5_SOURCE", "mt5")
TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)
INITIAL_BARS = int(os.getenv("MT5_CANDLE_INITIAL_BARS", "100"))
SYNC_INTERVAL = float(os.getenv("MT5_CANDLE_SYNC_INTERVAL", "30"))
RUN_ONCE = os.getenv("MT5_CANDLE_RUN_ONCE", "0") == "1"

TIMEFRAME_MAP = (
    ("1m", mt5.TIMEFRAME_M1),
    ("5m", mt5.TIMEFRAME_M5),
    ("15m", mt5.TIMEFRAME_M15),
    ("30m", mt5.TIMEFRAME_M30),
    ("1h", mt5.TIMEFRAME_H1),
    ("4h", mt5.TIMEFRAME_H4),
    ("1d", mt5.TIMEFRAME_D1),
)


def validate_configuration():
    if not TOKEN or len(TOKEN) < 32:
        raise RuntimeError("MT5_BRIDGE_TOKEN must contain at least 32 characters")

    if not API_URL or any(ord(c) < 33 or ord(c) == 127 for c in API_URL):
        raise RuntimeError("MT5_CANDLE_API_URL must be a valid URL")

    parsed = urlsplit(API_URL)
    hostname = parsed.hostname

    if parsed.scheme not in ("http", "https"):
        raise RuntimeError("MT5_CANDLE_API_URL must use HTTP or HTTPS")
    if not hostname:
        raise RuntimeError("MT5_CANDLE_API_URL must include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise RuntimeError("MT5_CANDLE_API_URL must not contain embedded credentials")
    if parsed.fragment:
        raise RuntimeError("MT5_CANDLE_API_URL must not contain a URL fragment")

    if parsed.scheme == "http":
        is_loopback = hostname.lower() == "localhost"
        if not is_loopback:
            try:
                is_loopback = ipaddress.ip_address(hostname).is_loopback
            except ValueError:
                is_loopback = False
        if not is_loopback:
            raise RuntimeError(
                "MT5_CANDLE_API_URL must use HTTPS for remote hosts; HTTP is allowed only for loopback"
            )

    if not 1 <= INITIAL_BARS <= 500:
        raise RuntimeError("MT5_CANDLE_INITIAL_BARS must be between 1 and 500")
    if not 5 <= SYNC_INTERVAL <= 3600:
        raise RuntimeError("MT5_CANDLE_SYNC_INTERVAL must be between 5 and 3600 seconds")


def initialize_terminal() -> bool:
    if not mt5.initialize(path=TERMINAL_PATH, timeout=30000):
        logger.error("MT5 initialization failed: %s", mt5.last_error())
        return False

    terminal = mt5.terminal_info()
    if terminal is None or not terminal.connected:
        logger.error("MT5 terminal is not connected to its broker")
        mt5.shutdown()
        return False

    if not mt5.symbol_select(SYMBOL, True):
        logger.error("Unable to select symbol %s: %s", SYMBOL, mt5.last_error())
        mt5.shutdown()
        return False

    return True


def _decimal_str(value) -> str:
    return format(Decimal(str(value)), "f")


def post_candle(payload: dict) -> str:
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-MT5-Bridge-Token": TOKEN,
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as resp:
            return "inserted" if resp.status == 201 else "duplicate"
    except HTTPError as exc:
        if exc.code == 409:
            # Expected when syncing older bars already behind the latest persisted candle.
            return "skipped"
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc}") from exc


def sync_timeframe(tf_label: str, mt5_tf: int, count: int) -> tuple[int, int]:
    # Start at pos=1 to fetch ONLY completed/closed candles (never the forming bar 0).
    rates = mt5.copy_rates_from_pos(SYMBOL, mt5_tf, 1, count)
    if rates is None or len(rates) == 0:
        logger.warning("No completed MT5 rates returned for %s %s", SYMBOL, tf_label)
        return 0, 0

    # Sort oldest -> newest to satisfy strict chronological ingestion ordering.
    ordered = sorted(rates, key=lambda r: int(r["time"]))
    inserted = 0
    skipped = 0

    for row in ordered:
        ts = datetime.fromtimestamp(int(row["time"]), tz=timezone.utc)
        payload = {
            "instrument": INSTRUMENT,
            "timeframe": tf_label,
            "timestamp": ts.isoformat(),
            "open": _decimal_str(row["open"]),
            "high": _decimal_str(row["high"]),
            "low": _decimal_str(row["low"]),
            "close": _decimal_str(row["close"]),
            "volume": _decimal_str(int(row["tick_volume"])),
            "source": SOURCE,
            "is_complete": True,
        }
        outcome = post_candle(payload)
        if outcome == "inserted":
            inserted += 1
        else:
            skipped += 1

    return inserted, skipped


def main() -> int:
    validate_configuration()

    if not initialize_terminal():
        return 1

    logger.info(
        "MT5 candle bridge started (symbol=%s instrument=%s source=%s url=%s)",
        SYMBOL,
        INSTRUMENT,
        SOURCE,
        API_URL,
    )

    try:
        first_run = True
        while True:
            count = INITIAL_BARS if first_run else 5
            for tf_label, mt5_tf in TIMEFRAME_MAP:
                try:
                    ins, skip = sync_timeframe(tf_label, mt5_tf, count)
                    if ins > 0 or first_run:
                        logger.info(
                            "Synced %s %s: inserted=%d skipped=%d",
                            INSTRUMENT,
                            tf_label,
                            ins,
                            skip,
                        )
                except Exception as exc:
                    logger.error("Failed syncing %s %s: %s", INSTRUMENT, tf_label, exc)

            first_run = False
            if RUN_ONCE:
                break
            time.sleep(SYNC_INTERVAL)
    except KeyboardInterrupt:
        logger.info("MT5 candle bridge stopped by user")
    finally:
        mt5.shutdown()

    return 0


if __name__ == "__main__":
    sys.exit(main())
