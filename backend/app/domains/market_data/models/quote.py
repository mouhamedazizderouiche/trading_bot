import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


_INSTRUMENT_PATTERN = re.compile(r"^[A-Z0-9_]{3,20}$")


@dataclass(frozen=True, slots=True)
class MarketQuote:
    instrument: str
    bid: Decimal
    ask: Decimal
    timestamp: datetime
    source: str
    sequence: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, str):
            raise TypeError("Instrument must be a string")

        if not _INSTRUMENT_PATTERN.fullmatch(self.instrument):
            raise ValueError("Instrument format is invalid")

        for name, value in (("bid", self.bid), ("ask", self.ask)):
            if not isinstance(value, Decimal):
                raise TypeError(f"{name} must be a Decimal")

            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be finite and positive")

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

        if self.ask < self.bid:
            raise ValueError("Ask cannot be lower than bid")

        if not isinstance(self.timestamp, datetime):
            raise TypeError("Timestamp must be a datetime")

        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Timestamp must be timezone-aware")

        object.__setattr__(
            self,
            "timestamp",
            self.timestamp.astimezone(timezone.utc),
        )

        if not isinstance(self.source, str):
            raise TypeError("Source must be a string")

        if (
            not self.source
            or self.source != self.source.strip()
            or len(self.source) > 64
            or any(ord(char) < 32 for char in self.source)
        ):
            raise ValueError("Source must be a valid non-empty identifier")

        if self.sequence is not None:
            if (
                type(self.sequence) is not int
                or self.sequence < 1
                or self.sequence > 2**63 - 1
            ):
                raise ValueError(
                    "Sequence must be a positive signed 64-bit integer"
                )
