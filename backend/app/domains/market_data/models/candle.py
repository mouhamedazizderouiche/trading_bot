import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


_INSTRUMENT_PATTERN = re.compile(r"^[A-Z0-9_]{3,20}$")
_SUPPORTED_TIMEFRAMES = frozenset({
    "1m",
    "5m",
    "15m",
    "30m",
    "1h",
    "4h",
    "1d",
})


def _validate_numeric_value(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal")

    if not value.is_finite():
        raise ValueError(f"{name} must be finite")

    if max(0, -value.as_tuple().exponent) > 8:
        raise ValueError(f"{name} supports at most 8 decimal places")

    integer_digits = max(
        0,
        len(value.as_tuple().digits) + value.as_tuple().exponent,
    )

    if integer_digits > 12:
        raise ValueError(
            f"{name} exceeds NUMERIC(20,8) integer capacity"
        )


@dataclass(frozen=True, slots=True)
class MarketCandle:
    instrument: str
    timeframe: str
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    source: str
    is_complete: bool

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, str):
            raise TypeError("Instrument must be a string")

        if not _INSTRUMENT_PATTERN.fullmatch(self.instrument):
            raise ValueError("Instrument format is invalid")

        if not isinstance(self.timeframe, str):
            raise TypeError("Timeframe must be a string")

        if self.timeframe not in _SUPPORTED_TIMEFRAMES:
            raise ValueError("Unsupported candle timeframe")

        if not isinstance(self.timestamp, datetime):
            raise TypeError("Timestamp must be a datetime")

        if (
            self.timestamp.tzinfo is None
            or self.timestamp.utcoffset() is None
        ):
            raise ValueError("Timestamp must be timezone-aware")

        object.__setattr__(
            self,
            "timestamp",
            self.timestamp.astimezone(timezone.utc),
        )

        for name, value in (
            ("open", self.open),
            ("high", self.high),
            ("low", self.low),
            ("close", self.close),
        ):
            _validate_numeric_value(name, value)

            if value <= 0:
                raise ValueError(f"{name} must be positive")

        if self.high < max(self.open, self.close, self.low):
            raise ValueError(
                "High must be greater than or equal to open, close, and low"
            )

        if self.low > min(self.open, self.close, self.high):
            raise ValueError(
                "Low must be less than or equal to open, close, and high"
            )

        _validate_numeric_value("volume", self.volume)

        if self.volume < 0:
            raise ValueError("Volume cannot be negative")

        if not isinstance(self.source, str):
            raise TypeError("Source must be a string")

        if (
            not self.source
            or self.source != self.source.strip()
            or len(self.source) > 64
            or any(ord(char) < 32 for char in self.source)
        ):
            raise ValueError("Source must be a valid non-empty identifier")

        if type(self.is_complete) is not bool:
            raise ValueError("Completion flag must be a boolean")

        if not self.is_complete:
            raise ValueError("Incomplete candles cannot be accepted")
