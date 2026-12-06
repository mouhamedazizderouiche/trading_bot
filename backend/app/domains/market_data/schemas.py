from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CandleTimeframe = Literal[
    "1m", "5m", "15m", "30m", "1h", "4h", "1d"
]


class MarketCandleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    instrument: str
    timeframe: CandleTimeframe
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    source: str
    is_complete: bool
    broker_epoch_raw: int | None = None
    broker_server_tz: str | None = None


class MarketQuoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    instrument: str
    bid: Decimal
    ask: Decimal
    timestamp: datetime
    source: str
    sequence: int | None
    broker_epoch_raw: int | None = None
    broker_server_tz: str | None = None


class MarketQuoteBridgeIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: str = Field(
        min_length=3,
        max_length=20,
        pattern=r"^[A-Z0-9_]+$",
    )
    bid: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    ask: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    timestamp: datetime
    source: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )
    sequence: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        le=2**63 - 1,
    )
    broker_epoch_raw: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        le=2**63 - 1,
    )
    broker_server_tz: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )

    @field_validator("bid", "ask", mode="before")
    @classmethod
    def require_decimal_string(cls, value):
        if not isinstance(value, str):
            raise ValueError("Prices must be supplied as decimal strings")
        return value

    @model_validator(mode="after")
    def validate_quote(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone")

        if self.ask < self.bid:
            raise ValueError("Ask cannot be lower than bid")

        return self


class MarketQuoteBridgeIngestResponse(BaseModel):
    inserted: bool
    quote: MarketQuoteRead


class MarketCandleBridgeIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: str = Field(
        min_length=3,
        max_length=20,
        pattern=r"^[A-Z0-9_]+$",
    )
    timeframe: CandleTimeframe
    timestamp: datetime
    open: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    high: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    low: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    close: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    volume: Decimal = Field(ge=0, max_digits=20, decimal_places=8)
    source: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )
    is_complete: Literal[True]
    broker_epoch_raw: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        le=2**63 - 1,
    )
    broker_server_tz: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )

    @field_validator("open", "high", "low", "close", "volume", mode="before")
    @classmethod
    def require_decimal_string(cls, value):
        if not isinstance(value, str):
            raise ValueError("OHLCV values must be supplied as decimal strings")
        return value

    @model_validator(mode="after")
    def validate_candle(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone")

        if self.high < max(self.open, self.close, self.low):
            raise ValueError("High cannot be lower than open, close, or low")

        if self.low > min(self.open, self.close, self.high):
            raise ValueError("Low cannot be higher than open, close, or high")

        return self


class MarketCandleBridgeIngestResponse(BaseModel):
    inserted: bool
    candle: MarketCandleRead
