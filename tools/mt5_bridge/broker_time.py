from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# PU Prime server time follows New York daylight-saving transitions.
_NEW_YORK = ZoneInfo("America/New_York")
_SERVER_OFFSET_FROM_NEW_YORK = timedelta(hours=7)


def mt5_server_epoch_to_utc(epoch_ms: int, now_utc=None) -> datetime:
    if isinstance(epoch_ms, bool) or not isinstance(epoch_ms, int) or epoch_ms <= 0:
        raise ValueError("MT5 timestamp must be a positive integer")

    reference = now_utc or datetime.now(timezone.utc)

    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("Reference time must be timezone-aware")

    reference = reference.astimezone(timezone.utc)
    new_york_offset = reference.astimezone(_NEW_YORK).utcoffset()

    if new_york_offset is None:
        raise ValueError("Could not determine New York UTC offset")

    broker_offset = _SERVER_OFFSET_FROM_NEW_YORK + new_york_offset

    # MT5 supplies the broker's wall-clock value encoded as epoch milliseconds.
    server_wall_clock = datetime.fromtimestamp(
        epoch_ms / 1000,
        tz=timezone.utc,
    ).replace(tzinfo=None)

    return (server_wall_clock - broker_offset).replace(tzinfo=timezone.utc)
