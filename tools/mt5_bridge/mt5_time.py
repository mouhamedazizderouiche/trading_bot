"""Timestamp helpers for values returned by the MetaTrader 5 Python API.

MT5 ``copy_rates_*`` (and broker-server tick epochs on many MT5 servers) return
pseudo-Unix epochs shifted by the broker server's DST-aware UTC offset (e.g.,
``Europe/Nicosia`` EET/EEST = UTC+2 winter / UTC+3 summer on MetaQuotes-Demo).
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
import time
from zoneinfo import ZoneInfo

DEFAULT_MT5_SERVER_TZ = "Europe/Nicosia"
SUPPORTED_NAMED_RULES = frozenset({
    "Europe/Nicosia",
    "Europe/Athens",
    "EET_EU_DST",
    "EET_US_DST",
    "UTC",
    "Etc/UTC",
    "AUTO",
})


def mt5_epoch_ms_to_utc(epoch_ms: int) -> datetime:
    """Convert a true Unix-epoch timestamp in milliseconds to aware UTC."""
    if isinstance(epoch_ms, bool) or not isinstance(epoch_ms, int) or epoch_ms <= 0:
        raise ValueError("MT5 timestamp must be a positive integer")

    seconds, milliseconds = divmod(epoch_ms, 1000)
    return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(
        microsecond=milliseconds * 1000,
    )


def _eu_dst_bounds_utc(year: int) -> tuple[int, int]:
    """EU DST (EET/EEST): last Sunday of March 01:00 UTC -> last Sunday of October 01:00 UTC."""
    mar31 = datetime(year, 3, 31, tzinfo=timezone.utc)
    last_sun_mar = 31 - (mar31.weekday() + 1) % 7
    dst_start = int(datetime(year, 3, last_sun_mar, 1, 0, tzinfo=timezone.utc).timestamp())

    oct31 = datetime(year, 10, 31, tzinfo=timezone.utc)
    last_sun_oct = 31 - (oct31.weekday() + 1) % 7
    dst_end = int(datetime(year, 10, last_sun_oct, 1, 0, tzinfo=timezone.utc).timestamp())
    return dst_start, dst_end


def _us_dst_bounds_utc(year: int) -> tuple[int, int]:
    """US DST (2007+: 2nd Sun Mar 07:00 UTC -> 1st Sun Nov 06:00 UTC; pre-2007: 1st Sun Apr -> last Sun Oct)."""
    if year >= 2007:
        mar1 = datetime(year, 3, 1, tzinfo=timezone.utc)
        first_sun_mar = 1 + (6 - mar1.weekday()) % 7
        dst_start = int(datetime(year, 3, first_sun_mar + 7, 7, 0, tzinfo=timezone.utc).timestamp())

        nov1 = datetime(year, 11, 1, tzinfo=timezone.utc)
        first_sun_nov = 1 + (6 - nov1.weekday()) % 7
        dst_end = int(datetime(year, 11, first_sun_nov, 6, 0, tzinfo=timezone.utc).timestamp())
    else:
        apr1 = datetime(year, 4, 1, tzinfo=timezone.utc)
        first_sun_apr = 1 + (6 - apr1.weekday()) % 7
        dst_start = int(datetime(year, 4, first_sun_apr, 7, 0, tzinfo=timezone.utc).timestamp())

        oct31 = datetime(year, 10, 31, tzinfo=timezone.utc)
        last_sun_oct = 31 - (oct31.weekday() + 1) % 7
        dst_end = int(datetime(year, 10, last_sun_oct, 6, 0, tzinfo=timezone.utc).timestamp())
    return dst_start, dst_end


def resolve_server_tz(server_tz: str | None = None) -> str:
    tz = (server_tz or os.getenv("MT5_SERVER_TZ") or DEFAULT_MT5_SERVER_TZ).strip()
    if not tz:
        return DEFAULT_MT5_SERVER_TZ
    if tz in SUPPORTED_NAMED_RULES:
        return tz
    # Validate arbitrary IANA timezone string
    try:
        ZoneInfo(tz)
    except Exception as exc:
        raise ValueError(f"Unsupported MT5_SERVER_TZ: {tz!r}") from exc
    return tz


def server_epoch_to_utc_epoch(srv_epoch_sec: int, server_tz: str | None = None) -> int:
    """Convert an MT5 broker-server pseudo-Unix epoch (seconds) to true UTC epoch (seconds)."""
    if isinstance(srv_epoch_sec, bool) or not isinstance(srv_epoch_sec, int) or srv_epoch_sec <= 0:
        raise ValueError("MT5 server epoch must be a positive integer")

    tz = resolve_server_tz(server_tz)
    if tz in ("UTC", "Etc/UTC"):
        return srv_epoch_sec

    yr = datetime.fromtimestamp(srv_epoch_sec, tz=timezone.utc).year
    if tz in ("Europe/Nicosia", "Europe/Athens", "EET_EU_DST"):
        dst_start, dst_end = _eu_dst_bounds_utc(yr)
        cand_utc3 = srv_epoch_sec - 3 * 3600
        if dst_start <= cand_utc3 < dst_end:
            return cand_utc3
        return srv_epoch_sec - 2 * 3600

    if tz == "EET_US_DST":
        dst_start, dst_end = _us_dst_bounds_utc(yr)
        cand_utc3 = srv_epoch_sec - 3 * 3600
        if dst_start <= cand_utc3 < dst_end:
            return cand_utc3
        return srv_epoch_sec - 2 * 3600

    # Generic IANA timezone fallback
    naive_srv = datetime.fromtimestamp(srv_epoch_sec, tz=timezone.utc).replace(tzinfo=None)
    aware_srv = naive_srv.replace(tzinfo=ZoneInfo(tz))
    return int(aware_srv.astimezone(timezone.utc).timestamp())


def server_epoch_to_utc(srv_epoch_sec: int, server_tz: str | None = None) -> datetime:
    """Convert an MT5 broker-server pseudo-Unix epoch (seconds) to aware UTC datetime."""
    return datetime.fromtimestamp(server_epoch_to_utc_epoch(srv_epoch_sec, server_tz), tz=timezone.utc)


def server_epoch_ms_to_utc(srv_epoch_ms: int, server_tz: str | None = None) -> datetime:
    """Convert an MT5 broker-server pseudo-Unix epoch (ms) to aware UTC datetime."""
    if isinstance(srv_epoch_ms, bool) or not isinstance(srv_epoch_ms, int) or srv_epoch_ms <= 0:
        raise ValueError("MT5 server timestamp (ms) must be a positive integer")
    sec, ms = divmod(srv_epoch_ms, 1000)
    utc_sec = server_epoch_to_utc_epoch(sec, server_tz)
    return datetime.fromtimestamp(utc_sec, tz=timezone.utc).replace(microsecond=ms * 1000)


def detect_live_server_offset_sec(
    tick_epoch_sec: int,
    now_utc_epoch: float | None = None,
) -> int:
    """Detect live broker server offset vs UTC snapped to 30-minute increments."""
    if isinstance(tick_epoch_sec, bool) or not isinstance(tick_epoch_sec, int) or tick_epoch_sec <= 0:
        raise ValueError("tick_epoch_sec must be a positive integer")
    ref = time.time() if now_utc_epoch is None else float(now_utc_epoch)
    raw_diff = tick_epoch_sec - ref
    snapped = int(round(raw_diff / 1800.0) * 1800)
    if abs(snapped) > 14 * 3600:
        raise ValueError(f"Detected server offset {snapped}s exceeds +/-14h sanity limit")
    return snapped
