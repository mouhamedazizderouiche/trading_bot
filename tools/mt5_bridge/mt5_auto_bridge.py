"""Unified, zero-config, read-only MT5 bridge for XAUUSD quotes + candles.

Designed so multiple clients can run it without editing any code:
- Auto-loads MT5_BRIDGE_TOKEN from the repository `.env` if not set in env.
- Auto-attaches to whichever MetaTrader 5 terminal is already open/logged in.
- Auto-detects the broker's Gold symbol (XAUUSD, XAUUSD.s, XAUUSDm, GOLD, etc.).
- Uses a single MT5 connection to stream BOTH:
    1) Live XAUUSD quotes -> POST /api/v1/market-data/quotes/ingest
    2) Completed OHLCV candles (M1..D1, skipping forming bar 0) -> POST /api/v1/market-data/candles/ingest
- Enforces the same security controls as mt5_quote_bridge.py:
  constant-time bridge token, HTTP redirect rejection, HTTPS required for
  non-loopback hosts, Decimal string encoding, strictly read-only MT5 calls.
"""

import ipaddress
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import MetaTrader5 as mt5

from mt5_time import (
    DEFAULT_MT5_SERVER_TZ,
    detect_live_server_offset_sec,
    mt5_epoch_ms_to_utc,
    resolve_server_tz,
    server_epoch_ms_to_utc,
    server_epoch_to_utc,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("mt5_auto_bridge")


class RejectRedirectHandler(HTTPRedirectHandler):
    """Prevent authenticated bridge requests from following redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urlopen(request, timeout=8):
    """Open a bridge request with HTTP redirects explicitly disabled."""
    opener = build_opener(RejectRedirectHandler())
    return opener.open(request, timeout=timeout)


def load_dotenv_fallback() -> None:
    """Load missing env vars from the project root `.env` without extra deps."""
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError as exc:
        logger.warning("Could not read .env fallback: %s", exc)


load_dotenv_fallback()

API_BASE = os.getenv("MT5_API_BASE", "http://127.0.0.1:8000").rstrip("/")
QUOTE_API_URL = os.getenv(
    "MT5_API_URL",
    f"{API_BASE}/api/v1/market-data/quotes/ingest",
)
CANDLE_API_URL = os.getenv(
    "MT5_CANDLE_API_URL",
    f"{API_BASE}/api/v1/market-data/candles/ingest",
)
ACCOUNT_API_URL = os.getenv(
    "MT5_ACCOUNT_API_URL",
    f"{API_BASE}/api/v1/market-data/mt5/account-snapshot",
)
TOKEN = os.getenv("MT5_BRIDGE_TOKEN")
CONFIGURED_SYMBOL = os.getenv("MT5_SYMBOL", "").strip()
INSTRUMENT = os.getenv("MT5_INSTRUMENT", "XAUUSD")
SOURCE = os.getenv("MT5_SOURCE", "mt5")
TERMINAL_PATH = os.getenv("MT5_TERMINAL_PATH", "").strip()

QUOTE_POLL_INTERVAL = float(os.getenv("MT5_POLL_INTERVAL", "0.5"))
CANDLE_SYNC_INTERVAL = float(os.getenv("MT5_CANDLE_SYNC_INTERVAL", "30"))
INITIAL_BARS = int(os.getenv("MT5_CANDLE_INITIAL_BARS", "100"))

PREFERRED_GOLD_SYMBOLS = (
    "XAUUSD",
    "XAUUSD.s",
    "XAUUSDm",
    "XAUUSD.r",
    "XAUUSD.raw",
    "XAUUSD.pro",
    "XAUUSDc",
    "XAUUSD_",
    "GOLD",
    "GOLD.s",
    "GOLDm",
)

TIMEFRAME_MAP = (
    ("1m", mt5.TIMEFRAME_M1),
    ("5m", mt5.TIMEFRAME_M5),
    ("15m", mt5.TIMEFRAME_M15),
    ("30m", mt5.TIMEFRAME_M30),
    ("1h", mt5.TIMEFRAME_H1),
    ("4h", mt5.TIMEFRAME_H4),
    ("1d", mt5.TIMEFRAME_D1),
)


def _validate_url(name: str, url: str) -> None:
    if not url or any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise RuntimeError(f"{name} must be a valid URL without whitespace")
    parsed = urlsplit(url)
    hostname = parsed.hostname
    if parsed.scheme not in ("http", "https"):
        raise RuntimeError(f"{name} must use HTTP or HTTPS")
    if not hostname:
        raise RuntimeError(f"{name} must include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise RuntimeError(f"{name} must not contain embedded credentials")
    if parsed.fragment:
        raise RuntimeError(f"{name} must not contain a URL fragment")
    if parsed.scheme == "http":
        is_loopback = hostname.lower() == "localhost"
        if not is_loopback:
            try:
                is_loopback = ipaddress.ip_address(hostname).is_loopback
            except ValueError:
                is_loopback = False
        if not is_loopback:
            raise RuntimeError(
                f"{name} must use HTTPS for remote hosts; HTTP is allowed only for loopback"
            )


def validate_configuration() -> None:
    if not TOKEN or len(TOKEN) < 32:
        raise RuntimeError(
            "MT5_BRIDGE_TOKEN must contain at least 32 characters (set in .env or environment)"
        )
    _validate_url("MT5_API_URL", QUOTE_API_URL)
    _validate_url("MT5_CANDLE_API_URL", CANDLE_API_URL)
    if not 0.1 <= QUOTE_POLL_INTERVAL <= 5:
        raise RuntimeError("MT5_POLL_INTERVAL must be between 0.1 and 5 seconds")
    if not 5 <= CANDLE_SYNC_INTERVAL <= 3600:
        raise RuntimeError("MT5_CANDLE_SYNC_INTERVAL must be between 5 and 3600 seconds")
    if not 1 <= INITIAL_BARS <= 500:
        raise RuntimeError("MT5_CANDLE_INITIAL_BARS must be between 1 and 500")


def detect_gold_symbol() -> str | None:
    """Find the active broker's Gold (XAUUSD) symbol automatically."""
    if CONFIGURED_SYMBOL:
        if mt5.symbol_select(CONFIGURED_SYMBOL, True):
            return CONFIGURED_SYMBOL
        logger.warning(
            "Configured MT5_SYMBOL=%s not found; falling back to auto-detection",
            CONFIGURED_SYMBOL,
        )

    for candidate in PREFERRED_GOLD_SYMBOLS:
        info = mt5.symbol_info(candidate)
        if info is not None and mt5.symbol_select(candidate, True):
            return candidate

    all_symbols = mt5.symbols_get() or ()
    for sym in all_symbols:
        name = sym.name
        upper = name.upper()
        if upper.startswith("XAUUSD") or upper == "GOLD":
            if mt5.symbol_select(name, True):
                return name

    return None


def connect_mt5() -> str | None:
    """Attach to the already-open MT5 terminal (or configured path) and detect Gold."""
    initialized = (
        mt5.initialize(path=TERMINAL_PATH, timeout=30000)
        if TERMINAL_PATH
        else mt5.initialize(timeout=30000)
    )
    if not initialized:
        logger.error("MT5 initialize failed: %s", mt5.last_error())
        return None

    terminal = mt5.terminal_info()
    if terminal is None or not terminal.connected:
        logger.error("MT5 terminal is not connected to its broker")
        mt5.shutdown()
        return None

    symbol = detect_gold_symbol()
    if symbol is None:
        logger.error("Could not auto-detect any XAUUSD/GOLD symbol in MetaTrader 5")
        mt5.shutdown()
        return None

    account = mt5.account_info()
    acct_server = account.server if account else "unknown"
    logger.info(
        "Connected to MT5 (server=%s, auto-detected symbol=%s -> %s)",
        acct_server,
        symbol,
        INSTRUMENT,
    )
    return symbol


def _decimal_str(value) -> str:
    return format(Decimal(str(value)), "f")


def _post_json(url: str, payload: dict) -> int:
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-MT5-Bridge-Token": TOKEN,
        },
        method="POST",
    )
    with urlopen(req, timeout=8) as resp:
        return resp.status


def push_latest_quote(symbol: str, last_tick_msc: int) -> int:
    tick = mt5.symbol_info_tick(symbol)
    if tick is None or tick.bid <= 0 or tick.ask < tick.bid:
        return last_tick_msc

    tick_msc = int(tick.time_msc)
    if tick_msc <= last_tick_msc:
        return last_tick_msc

    server_tz = resolve_server_tz(os.getenv("MT5_SERVER_TZ", DEFAULT_MT5_SERVER_TZ))
    if server_tz == "AUTO":
        offset_sec = detect_live_server_offset_sec(tick_msc // 1000)
        ts = mt5_epoch_ms_to_utc(tick_msc - offset_sec * 1000)
    else:
        ts = server_epoch_ms_to_utc(tick_msc, server_tz)
    payload = {
        "instrument": INSTRUMENT,
        "bid": _decimal_str(tick.bid),
        "ask": _decimal_str(tick.ask),
        "timestamp": ts.isoformat(),
        "source": SOURCE,
        "sequence": tick_msc,
        "broker_epoch_raw": tick_msc,
        "broker_server_tz": server_tz,
    }
    try:
        _post_json(QUOTE_API_URL, payload)
        return tick_msc
    except HTTPError as exc:
        if exc.code in (409, 422):
            return tick_msc
        logger.warning("Quote ingest HTTP %s", exc.code)
        return last_tick_msc
    except (URLError, TimeoutError, OSError) as exc:
        logger.warning("Quote ingest network error: %s", exc)
        return last_tick_msc


def sync_all_candles(symbol: str, count: int) -> None:
    for tf_label, mt5_tf in TIMEFRAME_MAP:
        # pos=1 skips the live forming bar (pos=0) so only completed candles are stored.
        rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 1, count)
        if rates is None or len(rates) == 0:
            continue

        ordered = sorted(rates, key=lambda r: int(r["time"]))
        inserted = 0
        server_tz = resolve_server_tz(os.getenv("MT5_SERVER_TZ", DEFAULT_MT5_SERVER_TZ))
        for row in ordered:
            raw_epoch = int(row["time"])
            ts = server_epoch_to_utc(raw_epoch, server_tz if server_tz != "AUTO" else DEFAULT_MT5_SERVER_TZ)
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
                "broker_epoch_raw": raw_epoch,
                "broker_server_tz": server_tz,
            }
            try:
                status_code = _post_json(CANDLE_API_URL, payload)
                if status_code == 201:
                    inserted += 1
            except HTTPError as exc:
                if exc.code == 409:
                    continue
                logger.warning("Candle ingest (%s) HTTP %s", tf_label, exc.code)
                break
            except (URLError, TimeoutError, OSError) as exc:
                logger.warning("Candle ingest (%s) network error: %s", tf_label, exc)
                break

        if inserted > 0:
            logger.info("Synced %s %s: +%d completed candles", INSTRUMENT, tf_label, inserted)


def push_account_snapshot() -> None:
    """Read real MT5 broker account info + open positions (read-only) and report to backend."""
    acct = mt5.account_info()
    if acct is None:
        return
    mode_map = {
        getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0): "DEMO",
        getattr(mt5, "ACCOUNT_TRADE_MODE_CONTEST", 1): "CONTEST",
        getattr(mt5, "ACCOUNT_TRADE_MODE_REAL", 2): "REAL",
    }
    trade_mode = mode_map.get(int(getattr(acct, "trade_mode", -1)), "UNKNOWN")
    server_tz = resolve_server_tz(os.getenv("MT5_SERVER_TZ", DEFAULT_MT5_SERVER_TZ))
    tz_for_pos = server_tz if server_tz != "AUTO" else DEFAULT_MT5_SERVER_TZ

    raw_positions = mt5.positions_get() or ()
    positions_payload = []
    for p in raw_positions:
        side = "BUY" if int(getattr(p, "type", 0)) == 0 else "SELL"
        pos_ts = server_epoch_to_utc(int(getattr(p, "time", 0)), tz_for_pos) if getattr(p, "time", 0) else datetime.now(timezone.utc)
        positions_payload.append(
            {
                "ticket": int(p.ticket),
                "symbol": str(p.symbol),
                "side": side,
                "volume": _decimal_str(p.volume),
                "price_open": _decimal_str(p.price_open),
                "price_current": _decimal_str(p.price_current),
                "sl": _decimal_str(p.sl),
                "tp": _decimal_str(p.tp),
                "profit": _decimal_str(p.profit),
                "swap": _decimal_str(p.swap),
                "magic": int(getattr(p, "magic", 0)),
                "time_utc": pos_ts.isoformat(),
            }
        )

    payload = {
        "login": int(acct.login),
        "server": str(acct.server),
        "trade_mode": trade_mode,
        "currency": str(acct.currency),
        "leverage": int(acct.leverage),
        "balance": _decimal_str(acct.balance),
        "equity": _decimal_str(acct.equity),
        "margin": _decimal_str(acct.margin),
        "margin_free": _decimal_str(acct.margin_free),
        "profit": _decimal_str(acct.profit),
        "open_positions": positions_payload,
        "reported_at": datetime.now(timezone.utc).isoformat(),
        "source": "mt5_bridge",
    }
    try:
        _post_json(ACCOUNT_API_URL, payload)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.warning("Account snapshot ingest skipped: %s", exc)


def main() -> int:
    validate_configuration()
    backoff = 2.0

    try:
        while True:
            symbol = connect_mt5()
            if symbol is None:
                logger.info("Retrying MT5 connection in %.0fs...", backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                continue

            backoff = 2.0
            last_tick_msc = 0
            last_candle_sync = 0.0
            last_account_sync = 0.0
            first_sync = True

            try:
                while True:
                    terminal = mt5.terminal_info()
                    if terminal is None or not terminal.connected:
                        logger.warning("MT5 disconnected; reconnecting...")
                        break

                    now_mono = time.monotonic()
                    if first_sync or (now_mono - last_account_sync) >= 10.0:
                        push_account_snapshot()
                        last_account_sync = now_mono

                    if first_sync or (now_mono - last_candle_sync) >= CANDLE_SYNC_INTERVAL:
                        sync_all_candles(symbol, INITIAL_BARS if first_sync else 5)
                        last_candle_sync = now_mono
                        first_sync = False

                    last_tick_msc = push_latest_quote(symbol, last_tick_msc)
                    time.sleep(QUOTE_POLL_INTERVAL)
            finally:
                mt5.shutdown()
    except KeyboardInterrupt:
        logger.info("MT5 auto bridge stopped by user")
        return 0


if __name__ == "__main__":
    sys.exit(main())
