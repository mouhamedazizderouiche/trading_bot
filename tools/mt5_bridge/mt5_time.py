"""Timestamp helpers for values returned by the MetaTrader 5 Python API."""

from datetime import datetime, timezone


def mt5_epoch_ms_to_utc(epoch_ms: int) -> datetime:
    """Convert an MT5 Unix-epoch timestamp in milliseconds to aware UTC.

    MT5 tick ``time_msc`` values are Unix epoch milliseconds. They already
    identify an absolute instant; broker-server display timezone offsets must
    not be applied to them.
    """
    if isinstance(epoch_ms, bool) or not isinstance(epoch_ms, int) or epoch_ms <= 0:
        raise ValueError("MT5 timestamp must be a positive integer")

    seconds, milliseconds = divmod(epoch_ms, 1000)
    return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(
        microsecond=milliseconds * 1000,
    )