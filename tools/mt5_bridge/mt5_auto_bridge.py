"""Unified, zero-config MT5 bridge for XAUUSD quotes, candles, account snapshots, and Mode 2 execution.

Designed so each self-hosted user can run it against their own local MetaTrader 5 terminal:
- Auto-loads MT5_BRIDGE_TOKEN from the repository `.env` if not set in env.
- Auto-attaches to whichever MetaTrader 5 terminal is already open/logged in.
- Auto-detects the broker's Gold symbol (XAUUSD, XAUUSD.s, XAUUSDm, GOLD, etc.).
- Uses a single MT5 connection to stream:
    1) Live XAUUSD quotes -> POST /api/v1/market-data/quotes/ingest
    2) Completed OHLCV candles (M1..D1, skipping forming bar 0) -> POST /api/v1/market-data/candles/ingest
    3) Account snapshots, open positions & broker deals -> MT5 bridge routes
    4) Serialized Mode 2 order execution (OPEN/CLOSE) via mt5.order_send
- Security controls: constant-time bridge token, HTTP redirect rejection,
  HTTPS required for non-loopback hosts, Decimal string encoding.
"""

import ipaddress
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import MetaTrader5 as mt5

from mt5_time import (
    DEFAULT_MT5_SERVER_TZ,
    detect_live_server_offset_sec,
    mt5_epoch_ms_to_utc,
    resolve_live_tick_utc,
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
INTENTS_API_URL = os.getenv(
    "MT5_INTENTS_API_URL",
    f"{API_BASE}/api/v1/market-data/mt5/intents/pending",
)
INTENT_RESULT_BASE_URL = os.getenv(
    "MT5_INTENT_RESULT_BASE_URL",
    f"{API_BASE}/api/v1/market-data/mt5/intents",
)
DEALS_API_URL = os.getenv(
    "MT5_DEALS_API_URL",
    f"{API_BASE}/api/v1/market-data/mt5/deals/ingest",
)
TOKEN = os.getenv("MT5_BRIDGE_TOKEN")
CONFIGURED_SYMBOL = os.getenv("MT5_SYMBOL", "").strip()
INSTRUMENT = os.getenv("MT5_INSTRUMENT", "XAUUSD")
SOURCE = os.getenv("MT5_SOURCE", "mt5")
TERMINAL_PATH = os.getenv("MT5_TERMINAL_PATH", "").strip()

QUOTE_POLL_INTERVAL = float(os.getenv("MT5_POLL_INTERVAL", "0.25"))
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
    _validate_url("MT5_ACCOUNT_API_URL", ACCOUNT_API_URL)
    _validate_url("MT5_INTENTS_API_URL", INTENTS_API_URL)
    _validate_url("MT5_INTENT_RESULT_BASE_URL", INTENT_RESULT_BASE_URL)
    _validate_url("MT5_DEALS_API_URL", DEALS_API_URL)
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
    ts, _offset_sec, tz_mode = resolve_live_tick_utc(
        tick_msc,
        configured_tz=server_tz,
        fallback_tz=DEFAULT_MT5_SERVER_TZ,
    )
    payload = {
        "instrument": INSTRUMENT,
        "bid": _decimal_str(tick.bid),
        "ask": _decimal_str(tick.ask),
        "timestamp": ts.isoformat(),
        "source": SOURCE,
        "broker_epoch_raw": tick_msc,
        "broker_server_tz": tz_mode[:64],
    }
    try:
        _post_json(QUOTE_API_URL, payload)
        return tick_msc
    except HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        if exc.code == 409:
            logger.debug("Quote ingest HTTP 409: %s", body)
            return tick_msc
        if exc.code == 422:
            logger.warning("Quote ingest HTTP 422: %s", body)
            return tick_msc
        logger.warning("Quote ingest HTTP %s: %s", exc.code, body)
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
        effective_candle_tz = server_tz if server_tz != "AUTO" else DEFAULT_MT5_SERVER_TZ
        for row in ordered:
            raw_epoch = int(row["time"])
            ts = server_epoch_to_utc(raw_epoch, effective_candle_tz)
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
                "broker_server_tz": effective_candle_tz,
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


def _get_json(url: str) -> dict:
    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "X-MT5-Bridge-Token": TOKEN,
        },
        method="GET",
    )
    with urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _resolve_filling_mode(sym_info) -> int:
    fm = int(getattr(sym_info, "filling_mode", 0))
    if fm & 2:
        return int(getattr(mt5, "ORDER_FILLING_IOC", 1))
    if fm & 1:
        return int(getattr(mt5, "ORDER_FILLING_FOK", 0))
    return int(getattr(mt5, "ORDER_FILLING_RETURN", 2))


def push_account_snapshot(symbol: str | None = None) -> None:
    """Read real MT5 broker account info, margin mode, symbol specs, and open positions."""
    acct = mt5.account_info()
    if acct is None:
        return
    mode_map = {
        getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0): "DEMO",
        getattr(mt5, "ACCOUNT_TRADE_MODE_CONTEST", 1): "CONTEST",
        getattr(mt5, "ACCOUNT_TRADE_MODE_REAL", 2): "REAL",
    }
    margin_map = {
        getattr(mt5, "ACCOUNT_MARGIN_MODE_RETAIL_NETTING", 0): "netting",
        getattr(mt5, "ACCOUNT_MARGIN_MODE_EXCHANGE", 1): "netting",
        getattr(mt5, "ACCOUNT_MARGIN_MODE_RETAIL_HEDGING", 2): "hedging",
    }
    trade_mode = mode_map.get(int(getattr(acct, "trade_mode", -1)), "UNKNOWN")
    margin_mode = margin_map.get(int(getattr(acct, "margin_mode", -1)), "unknown")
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

    sym_spec = None
    if symbol:
        info = mt5.symbol_info(symbol)
        if info is not None:
            sym_spec = {
                "symbol": str(info.name),
                "digits": int(getattr(info, "digits", 2)),
                "point": _decimal_str(getattr(info, "point", 0.01)),
                "trade_tick_size": _decimal_str(getattr(info, "trade_tick_size", 0.01)),
                "trade_contract_size": _decimal_str(getattr(info, "trade_contract_size", 100.0)),
                "volume_min": _decimal_str(getattr(info, "volume_min", 0.01)),
                "volume_max": _decimal_str(getattr(info, "volume_max", 100.0)),
                "volume_step": _decimal_str(getattr(info, "volume_step", 0.01)),
                "trade_stops_level": int(getattr(info, "trade_stops_level", 0)),
                "trade_freeze_level": int(getattr(info, "trade_freeze_level", 0)),
            }

    payload = {
        "login": int(acct.login),
        "server": str(acct.server),
        "trade_mode": trade_mode,
        "margin_mode": margin_mode,
        "currency": str(acct.currency),
        "leverage": int(acct.leverage),
        "balance": _decimal_str(acct.balance),
        "equity": _decimal_str(acct.equity),
        "margin": _decimal_str(acct.margin),
        "margin_free": _decimal_str(acct.margin_free),
        "profit": _decimal_str(acct.profit),
        "open_positions": positions_payload,
        "symbol_spec": sym_spec,
        "reported_at": datetime.now(timezone.utc).isoformat(),
        "source": "mt5_bridge",
    }
    try:
        _post_json(ACCOUNT_API_URL, payload)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.warning("Account snapshot ingest skipped: %s", exc)


def sync_broker_deals() -> None:
    """Read real MT5 deal history (last 24h) and report to backend as accounting source of truth."""
    acct = mt5.account_info()
    if acct is None:
        return
    now_utc = datetime.now(timezone.utc)
    raw_deals = mt5.history_deals_get(now_utc - timedelta(hours=24), now_utc + timedelta(hours=14))
    if not raw_deals:
        return

    server_tz = resolve_server_tz(os.getenv("MT5_SERVER_TZ", DEFAULT_MT5_SERVER_TZ))
    tz_use = server_tz if server_tz != "AUTO" else DEFAULT_MT5_SERVER_TZ
    entry_map = {0: "IN", 1: "OUT", 2: "INOUT", 3: "OUT_BY"}
    deals_payload = []
    for d in raw_deals:
        d_type = int(getattr(d, "type", -1))
        if d_type not in (0, 1):  # Only BUY (0) and SELL (1) trade deals
            continue
        vol = float(getattr(d, "volume", 0.0))
        price = float(getattr(d, "price", 0.0))
        if vol <= 0 or price <= 0:
            continue
        d_ts = server_epoch_to_utc(int(getattr(d, "time", 0)), tz_use) if getattr(d, "time", 0) else now_utc
        deals_payload.append(
            {
                "deal_ticket": int(d.ticket),
                "order_ticket": int(getattr(d, "order", 0)) or None,
                "mt5_position_id": int(getattr(d, "position_id", 0)) or None,
                "magic_number": int(getattr(d, "magic", 0)) or None,
                "instrument": str(getattr(d, "symbol", INSTRUMENT)) or INSTRUMENT,
                "entry_type": entry_map.get(int(getattr(d, "entry", 0)), "IN"),
                "side": "BUY" if d_type == 0 else "SELL",
                "volume": _decimal_str(vol),
                "price": _decimal_str(price),
                "commission": _decimal_str(getattr(d, "commission", 0.0)),
                "swap": _decimal_str(getattr(d, "swap", 0.0)),
                "profit": _decimal_str(getattr(d, "profit", 0.0)),
                "fee": _decimal_str(getattr(d, "fee", 0.0)),
                "broker_timestamp": d_ts.isoformat(),
            }
        )
    if not deals_payload:
        return
    try:
        _post_json(
            DEALS_API_URL,
            {"login": int(acct.login), "server": str(acct.server), "deals": deals_payload},
        )
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.warning("Broker deals ingest skipped: %s", exc)


def _report_intent_result(intent_id: int, payload: dict) -> None:
    url = f"{INTENT_RESULT_BASE_URL}/{intent_id}/result"
    for attempt in range(1, 4):
        try:
            _post_json(url, payload)
            return
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            if attempt == 3:
                logger.warning(
                    "Failed reporting intent #%s result after %s attempts: %s",
                    intent_id,
                    attempt,
                    exc,
                )
            else:
                time.sleep(0.5 * attempt)


def poll_and_execute_intents(symbol: str) -> None:
    """Single-writer serialized execution loop: claims pending intents and runs real mt5.order_send."""
    acct = mt5.account_info()
    if acct is None:
        return
    query = urlencode({"login": int(acct.login), "server": str(acct.server)})
    try:
        data = _get_json(f"{INTENTS_API_URL}?{query}")
    except (HTTPError, URLError, TimeoutError, OSError):
        return

    intents = data.get("intents") or []
    if not intents:
        return

    sym_info = mt5.symbol_info(symbol)
    if sym_info is None:
        return
    filling = _resolve_filling_mode(sym_info)

    for intent in intents:
        intent_id = int(intent["id"])
        kind = str(intent["kind"])
        snap = intent.get("request_snapshot") or {}
        magic = int(snap.get("magic_number", 0))

        try:
            if kind == "open":
                now_utc = datetime.now(timezone.utc)
                expires_raw = intent.get("expires_at")
                if expires_raw:
                    try:
                        exp_dt = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
                        if now_utc >= exp_dt:
                            _report_intent_result(
                                intent_id,
                                {"status": "REJECTED", "reason": "Open intent expired before MT5 send."},
                            )
                            continue
                    except ValueError:
                        pass

                if now_utc.hour in (21, 22):
                    _report_intent_result(
                        intent_id,
                        {"status": "REJECTED", "reason": "Bridge rollover guard active (21:00-23:00 UTC)."},
                    )
                    continue

                tick = mt5.symbol_info_tick(symbol)
                if tick is None or tick.bid <= 0 or tick.ask <= 0 or tick.ask < tick.bid:
                    _report_intent_result(
                        intent_id,
                        {"status": "REJECTED", "reason": "No valid MT5 tick available at send time."},
                    )
                    continue

                live_spread = float(tick.ask) - float(tick.bid)
                if live_spread > 0.60:
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "REJECTED",
                            "reason": f"Bridge spread guard active ({live_spread:.2f} > 0.60 USD).",
                        },
                    )
                    continue

                side = str(snap.get("side", "BUY")).upper()
                volume = float(snap.get("volume", "0.01"))
                sl = float(snap.get("stop_loss", "0"))
                tp = float(snap.get("take_profit", "0"))
                order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
                price = float(tick.ask if side == "BUY" else tick.bid)

                # Entry price drift & dynamic slippage guard
                entry_ref = float(snap.get("entry_price_ref") or 0.0)
                max_slip_usd = float(snap.get("max_slippage_points") or 1.0)
                if entry_ref > 0.0 and max_slip_usd > 0.0:
                    drift = abs(price - entry_ref)
                    if drift > max_slip_usd:
                        _report_intent_result(
                            intent_id,
                            {
                                "status": "REJECTED",
                                "reason": f"Entry drift guard active (|live {price:.2f} - ref {entry_ref:.2f}| = {drift:.2f} > max {max_slip_usd:.2f} USD).",
                            },
                        )
                        continue
                point_sz = float(getattr(sym_info, "point", 0.01) or 0.01)
                dyn_dev = int(round(max_slip_usd / max(point_sz, 1e-6)))
                dyn_dev = max(10, min(dyn_dev, 50))

                request = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": symbol,
                    "volume": volume,
                    "type": order_type,
                    "price": price,
                    "sl": sl,
                    "tp": tp,
                    "deviation": dyn_dev,
                    "magic": magic,
                    "comment": f"v1-i{intent_id}",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": filling,
                }
                res = mt5.order_send(request)
                if res is None:
                    _report_intent_result(
                        intent_id,
                        {"status": "UNKNOWN", "reason": f"mt5.order_send returned None: {mt5.last_error()}"},
                    )
                    continue

                retcode = int(res.retcode)
                order_ticket = int(getattr(res, "order", 0)) or None
                deal_ticket = int(getattr(res, "deal", 0)) or None
                raw_resp = {
                    "retcode": retcode,
                    "comment": str(getattr(res, "comment", "")),
                    "price": float(getattr(res, "price", 0.0)),
                    "volume": float(getattr(res, "volume", 0.0)),
                }

                if retcode == int(getattr(mt5, "TRADE_RETCODE_DONE", 10009)):
                    # Verify broker-side SL by re-reading live MT5 positions (match exact order_ticket first)
                    pos_id = order_ticket
                    verified_sl = False
                    live_positions = mt5.positions_get(symbol=symbol) or ()
                    matched_pos = next(
                        (p for p in live_positions if order_ticket and int(p.ticket) == order_ticket),
                        None,
                    )
                    if matched_pos is None:
                        matched_pos = next(
                            (p for p in reversed(live_positions) if int(getattr(p, "magic", 0)) == magic),
                            None,
                        )
                    if matched_pos is not None:
                        pos_id = int(matched_pos.ticket)
                        pos_sl = float(getattr(matched_pos, "sl", 0.0))
                        pos_open = float(getattr(matched_pos, "price_open", 0.0))
                        # Verify broker SL is present AND on the correct protective side of price_open
                        if side == "BUY":
                            verified_sl = pos_sl > 0 and (pos_open <= 0 or pos_sl < pos_open)
                        else:
                            verified_sl = pos_sl > 0 and (pos_open <= 0 or pos_sl > pos_open)
                    final_status = "POSITION_RECONCILED" if verified_sl else "FILLED"
                    logger.info(
                        "MT5 OPEN %s %s %.2f lots @ %.2f (SL=%.2f TP=%.2f) -> %s (ticket=%s)",
                        side, symbol, volume, raw_resp["price"], sl, tp, final_status, pos_id,
                    )
                    _report_intent_result(
                        intent_id,
                        {
                            "status": final_status,
                            "mt5_order_ticket": order_ticket,
                            "mt5_deal_ticket": deal_ticket,
                            "mt5_position_id": pos_id,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": "Broker-side SL verified" if verified_sl else "Filled; SL check pending",
                        },
                    )
                else:
                    logger.warning("MT5 OPEN rejected (retcode=%s, comment=%s)", retcode, raw_resp["comment"])
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "REJECTED",
                            "mt5_order_ticket": order_ticket,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": raw_resp["comment"] or f"MT5 retcode {retcode}",
                        },
                    )

            elif kind == "close":
                pos_ticket = int(snap.get("position_ticket", 0))
                live_pos = next(
                    (p for p in (mt5.positions_get() or ()) if int(p.ticket) == pos_ticket),
                    None,
                )
                if live_pos is None:
                    _report_intent_result(
                        intent_id,
                        {"status": "CLOSED", "mt5_position_id": pos_ticket, "reason": "Position already closed on MT5."},
                    )
                    continue

                pos_symbol = str(live_pos.symbol)
                close_tick = mt5.symbol_info_tick(pos_symbol)
                if close_tick is None or close_tick.bid <= 0 or close_tick.ask <= 0:
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "REJECTED",
                            "mt5_position_id": pos_ticket,
                            "reason": f"No MT5 tick available for {pos_symbol} at close time.",
                        },
                    )
                    continue

                is_buy = int(live_pos.type) == 0
                close_type = mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY
                close_price = float(close_tick.bid if is_buy else close_tick.ask)
                close_req = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": pos_symbol,
                    "position": pos_ticket,
                    "volume": float(live_pos.volume),
                    "type": close_type,
                    "price": close_price,
                    "deviation": 30,
                    "magic": magic,
                    "comment": f"v1-c{intent_id}",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": filling,
                }
                res = mt5.order_send(close_req)
                if res is None:
                    _report_intent_result(
                        intent_id,
                        {"status": "UNKNOWN", "mt5_position_id": pos_ticket, "reason": f"Close returned None: {mt5.last_error()}"},
                    )
                    continue
                retcode = int(res.retcode)
                raw_resp = {
                    "retcode": retcode,
                    "comment": str(getattr(res, "comment", "")),
                    "price": float(getattr(res, "price", 0.0)),
                }
                if retcode == int(getattr(mt5, "TRADE_RETCODE_DONE", 10009)):
                    logger.info("MT5 CLOSED ticket=%s @ %.2f", pos_ticket, raw_resp["price"])
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "CLOSED",
                            "mt5_order_ticket": int(getattr(res, "order", 0)) or None,
                            "mt5_deal_ticket": int(getattr(res, "deal", 0)) or None,
                            "mt5_position_id": pos_ticket,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": "Closed on MT5",
                        },
                    )
                else:
                    logger.warning("MT5 CLOSE rejected ticket=%s (retcode=%s)", pos_ticket, retcode)
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "REJECTED",
                            "mt5_position_id": pos_ticket,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": raw_resp["comment"] or f"MT5 close retcode {retcode}",
                        },
                    )

            elif kind == "modify_sl":
                pos_ticket = int(snap.get("position_ticket", 0))
                new_sl = float(snap.get("new_sl", "0"))
                new_tp = float(snap.get("new_tp", "0"))
                live_pos = next(
                    (p for p in (mt5.positions_get() or ()) if int(p.ticket) == pos_ticket),
                    None,
                )
                if live_pos is None:
                    _report_intent_result(
                        intent_id,
                        {"status": "CLOSED", "mt5_position_id": pos_ticket, "reason": "Position already closed before SL trail."},
                    )
                    continue
                pos_sym_info = mt5.symbol_info(str(live_pos.symbol)) or sym_info
                min_stop_pts = int(getattr(pos_sym_info, "trade_stops_level", 0) or 0)
                pt_sz = float(getattr(pos_sym_info, "point", 0.01) or 0.01)
                min_stop_dist = min_stop_pts * pt_sz
                mod_tick = mt5.symbol_info_tick(str(live_pos.symbol))
                if mod_tick is not None and min_stop_dist > 0:
                    ref_px = float(mod_tick.bid if int(live_pos.type) == 0 else mod_tick.ask)
                    if abs(ref_px - new_sl) < min_stop_dist:
                        _report_intent_result(
                            intent_id,
                            {
                                "status": "REJECTED",
                                "mt5_position_id": pos_ticket,
                                "reason": f"SL modify skipped: distance {abs(ref_px - new_sl):.2f} < broker stops_level {min_stop_dist:.2f}.",
                            },
                        )
                        continue
                mod_req = {
                    "action": mt5.TRADE_ACTION_SLTP,
                    "symbol": str(live_pos.symbol),
                    "position": pos_ticket,
                    "sl": new_sl,
                    "tp": new_tp if new_tp > 0 else float(live_pos.tp),
                    "magic": magic,
                }
                res = mt5.order_send(mod_req)
                if res is None:
                    _report_intent_result(
                        intent_id,
                        {"status": "UNKNOWN", "mt5_position_id": pos_ticket, "reason": f"SL modify returned None: {mt5.last_error()}"},
                    )
                    continue
                retcode = int(res.retcode)
                raw_resp = {"retcode": retcode, "comment": str(getattr(res, "comment", ""))}
                if retcode == int(getattr(mt5, "TRADE_RETCODE_DONE", 10009)):
                    logger.info("MT5 SL TRAILED ticket=%s -> sl=%.2f", pos_ticket, new_sl)
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "POSITION_RECONCILED",
                            "mt5_position_id": pos_ticket,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": f"Broker SL moved to {new_sl:.2f}",
                        },
                    )
                else:
                    _report_intent_result(
                        intent_id,
                        {
                            "status": "REJECTED",
                            "mt5_position_id": pos_ticket,
                            "mt5_retcode": retcode,
                            "raw_response_redacted": raw_resp,
                            "reason": raw_resp["comment"] or f"SL modify retcode {retcode}",
                        },
                    )
        except Exception as exc:
            logger.exception("Intent #%s execution error", intent_id)
            _report_intent_result(intent_id, {"status": "UNKNOWN", "reason": str(exc)})

    push_account_snapshot(symbol)
    sync_broker_deals()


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
            last_deals_sync = 0.0
            last_intent_poll = 0.0
            first_sync = True

            try:
                while True:
                    terminal = mt5.terminal_info()
                    if terminal is None or not terminal.connected:
                        logger.warning("MT5 disconnected; reconnecting...")
                        break

                    now_mono = time.monotonic()
                    if first_sync or (now_mono - last_account_sync) >= 3.0:
                        push_account_snapshot(symbol)
                        last_account_sync = now_mono

                    if first_sync or (now_mono - last_deals_sync) >= 10.0:
                        sync_broker_deals()
                        last_deals_sync = now_mono

                    if (now_mono - last_intent_poll) >= 1.0:
                        poll_and_execute_intents(symbol)
                        last_intent_poll = now_mono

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
