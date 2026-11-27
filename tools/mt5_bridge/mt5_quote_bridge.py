import json
import logging
import os
import ipaddress
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import urlsplit

import MetaTrader5 as mt5

from broker_time import mt5_server_epoch_to_utc


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

logger = logging.getLogger("mt5_bridge")


class RejectRedirectHandler(HTTPRedirectHandler):
    """Prevent authenticated bridge requests from following redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urlopen(request, timeout=5):
    """Open a bridge request with HTTP redirects explicitly disabled."""
    opener = build_opener(RejectRedirectHandler())
    return opener.open(request, timeout=timeout)

API_URL = os.getenv(
    "MT5_API_URL",
    "http://127.0.0.1:8000/api/v1/market-data/quotes/ingest",
)

TOKEN = os.getenv("MT5_BRIDGE_TOKEN")
SYMBOL = os.getenv("MT5_SYMBOL", "XAUUSD.s")
INSTRUMENT = os.getenv("MT5_INSTRUMENT", "XAUUSD")
SOURCE = os.getenv("MT5_SOURCE", "mt5")
TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)

POLL_INTERVAL = float(os.getenv("MT5_POLL_INTERVAL", "0.25"))

# Keep a failed quote only while it can still pass backend freshness checks.
MAX_PENDING_TICK_AGE_SECONDS = 3.0
MAX_FUTURE_TICK_SKEW_SECONDS = 2.0


def validate_configuration():
    if not TOKEN or len(TOKEN) < 32:
        raise RuntimeError(
            "MT5_BRIDGE_TOKEN must contain at least 32 characters"
        )

    if not API_URL or any(ord(char) < 33 or ord(char) == 127 for char in API_URL):
        raise RuntimeError("MT5_API_URL must be a valid URL without whitespace or control characters")

    try:
        parsed_url = urlsplit(API_URL)
        hostname = parsed_url.hostname
        port = parsed_url.port
    except ValueError as exc:
        raise RuntimeError("MT5_API_URL contains a malformed URL or invalid port") from exc

    if parsed_url.scheme not in ("http", "https"):
        raise RuntimeError("MT5_API_URL must use HTTP or HTTPS")

    if not hostname:
        raise RuntimeError("MT5_API_URL must include a hostname")

    if parsed_url.username is not None or parsed_url.password is not None:
        raise RuntimeError("MT5_API_URL must not contain embedded credentials")

    if parsed_url.fragment:
        raise RuntimeError("MT5_API_URL must not contain a URL fragment")

    if parsed_url.scheme == "http":
        is_loopback = hostname.lower() == "localhost"

        if not is_loopback:
            try:
                is_loopback = ipaddress.ip_address(hostname).is_loopback
            except ValueError:
                is_loopback = False

        if not is_loopback:
            raise RuntimeError(
                "MT5_API_URL must use HTTPS for remote hosts; HTTP is allowed only for loopback"
            )

    if not 0.05 <= POLL_INTERVAL <= 5:
        raise RuntimeError("MT5_POLL_INTERVAL must be between 0.05 and 5")

    if not SYMBOL or not INSTRUMENT or not SOURCE:
        raise RuntimeError("MT5 symbol, instrument and source are required")


def initialize_terminal():
    if not mt5.initialize(
        path=TERMINAL_PATH,
        timeout=30000,
    ):
        logger.error("MT5 initialization failed: %s", mt5.last_error())
        return False

    terminal = mt5.terminal_info()

    if terminal is None or not terminal.connected:
        logger.error("MT5 terminal is not connected to its broker")
        mt5.shutdown()
        return False

    if not mt5.symbol_select(SYMBOL, True):
        logger.error(
            "Could not select symbol %s: %s",
            SYMBOL,
            mt5.last_error(),
        )
        mt5.shutdown()
        return False

    logger.info(
        "MT5 connected. Symbol=%s Instrument=%s",
        SYMBOL,
        INSTRUMENT,
    )

    return True


def send_quote(tick):
    timestamp = mt5_server_epoch_to_utc(
        int(tick.time_msc),
    )

    payload = {
        "instrument": INSTRUMENT,
        "bid": format(Decimal(str(tick.bid)), "f"),
        "ask": format(Decimal(str(tick.ask)), "f"),
        "timestamp": timestamp.isoformat(timespec="milliseconds"),
        "source": SOURCE,
    }

    body = json.dumps(
        payload,
        separators=(",", ":"),
    ).encode("utf-8")

    request = Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-MT5-Bridge-Token": TOKEN,
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=5) as response:
            result = json.loads(response.read().decode("utf-8"))

            if result.get("inserted"):
                logger.info(
                    "Quote persisted: bid=%s ask=%s",
                    payload["bid"],
                    payload["ask"],
                )

            return True

    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise RuntimeError(
                f"Backend redirect rejected: HTTP {exc.code}"
            ) from exc

        if exc.code == 409:
            detail = exc.read().decode("utf-8", errors="replace")
            logger.warning(
                "Quote rejected due to stream conflict/order: %s",
                detail[:1500],
            )
            return None

        if exc.code == 422:
            detail = exc.read().decode("utf-8", errors="replace")
            logger.warning(
                "Quote rejected by validation: HTTP 422; details=%s",
                detail[:1500],
            )
            return None

        if exc.code == 401:
            raise RuntimeError("Backend rejected bridge credentials") from exc

        if exc.code in (408, 429) or exc.code >= 500:
            logger.warning("Transient backend HTTP error: %s", exc.code)
            return False

        if 400 <= exc.code < 500:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Backend rejected bridge request: HTTP {exc.code}; "
                f"details={detail[:1500]}"
            ) from exc

        logger.error("Unexpected backend HTTP status: %s", exc.code)
        return False

    except (URLError, TimeoutError, OSError) as exc:
        logger.error("Backend connection failed: %s", exc)
        return False



def update_delivery_state(result, tick_time_msc, last_tick_msc, retry_delay):
    """Update tick progress and backoff for a quote delivery result."""
    if result is True:
        return tick_time_msc, 1.0, 0.0

    if result is None:
        # Permanent rejection: do not retry the same broker tick forever.
        return tick_time_msc, 1.0, 0.0

    if result is False:
        # Transient failure: preserve the tick and apply exponential backoff.
        return (
            last_tick_msc,
            min(retry_delay * 2, 30),
            retry_delay,
        )

    raise ValueError("send_quote must return True, False, or None")

def is_pending_tick_fresh(
    tick,
    *,
    now_utc=None,
    pending_age_seconds=0.0,
):
    """Return whether a pending tick can still pass backend freshness checks."""
    if (
        pending_age_seconds < 0
        or pending_age_seconds > MAX_PENDING_TICK_AGE_SECONDS
    ):
        return False

    reference = now_utc or datetime.now(timezone.utc)

    timestamp = mt5_server_epoch_to_utc(
        int(tick.time_msc),
        now_utc=reference,
    )

    age_seconds = (
        reference.astimezone(timezone.utc) - timestamp
    ).total_seconds()

    return (
        -MAX_FUTURE_TICK_SKEW_SECONDS
        <= age_seconds
        <= MAX_PENDING_TICK_AGE_SECONDS
    )


def run():
    validate_configuration()

    if not initialize_terminal():
        raise RuntimeError("Unable to connect to MT5")

    last_tick_msc = 0
    delivery_retry_delay = 1.0
    reconnect_delay = 1.0

    pending_tick = None
    pending_since = None

    try:
        while True:
            terminal = mt5.terminal_info()

            if terminal is None or not terminal.connected:
                logger.warning("MT5 disconnected; attempting reconnection")

                if pending_tick is not None:
                    logger.warning(
                        "Discarding pending tick %s because MT5 disconnected",
                        pending_tick.time_msc,
                    )

                pending_tick = None
                pending_since = None
                last_tick_msc = 0
                delivery_retry_delay = 1.0

                mt5.shutdown()
                time.sleep(reconnect_delay)

                if not initialize_terminal():
                    reconnect_delay = min(reconnect_delay * 2, 30)
                    continue

                reconnect_delay = 1.0
                continue

            reconnect_delay = 1.0

            if pending_tick is None:
                tick = mt5.symbol_info_tick(SYMBOL)

                if tick is None:
                    logger.warning(
                        "No tick available for %s: %s",
                        SYMBOL,
                        mt5.last_error(),
                    )
                    time.sleep(POLL_INTERVAL)
                    continue

                if tick.time_msc <= last_tick_msc:
                    time.sleep(POLL_INTERVAL)
                    continue

                if tick.bid <= 0 or tick.ask < tick.bid:
                    logger.warning("Invalid broker tick received")
                    last_tick_msc = tick.time_msc
                    time.sleep(POLL_INTERVAL)
                    continue

                pending_tick = tick
                pending_since = time.monotonic()

            pending_age_seconds = time.monotonic() - pending_since

            if not is_pending_tick_fresh(
                pending_tick,
                pending_age_seconds=pending_age_seconds,
            ):
                logger.warning(
                    "Discarding stale pending tick %s; fetching latest quote",
                    pending_tick.time_msc,
                )

                last_tick_msc = max(last_tick_msc, pending_tick.time_msc)
                pending_tick = None
                pending_since = None
                delivery_retry_delay = 1.0

                time.sleep(POLL_INTERVAL)
                continue

            result = send_quote(pending_tick)

            last_tick_msc, delivery_retry_delay, wait_seconds = (
                update_delivery_state(
                    result,
                    pending_tick.time_msc,
                    last_tick_msc,
                    delivery_retry_delay,
                )
            )

            if result is not False:
                pending_tick = None
                pending_since = None

            if wait_seconds:
                time.sleep(wait_seconds)

            time.sleep(POLL_INTERVAL)

    finally:
        mt5.shutdown()
        logger.info("MT5 bridge stopped")


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
        mt5.shutdown()
    except Exception:
        logger.exception("MT5 bridge terminated")
        mt5.shutdown()
        sys.exit(1)
