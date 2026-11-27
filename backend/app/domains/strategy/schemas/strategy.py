from typing import Any
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class StrategyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=10000)


class StrategyStatusUpdate(BaseModel):
    status: str = Field(
        pattern=r"^(draft|active|paused|archived)$"
    )


class StrategyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class StrategyVersionCreate(BaseModel):
    instrument: str = Field(
        min_length=3,
        max_length=20,
        pattern=r"^[A-Za-z0-9_]+$",
    )
    timeframe: str = Field(min_length=1, max_length=20)
    configuration: dict[str, Any] = Field(default_factory=dict)


class StrategyVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    strategy_id: int
    version: int
    instrument: str
    timeframe: str
    configuration: dict[str, Any]
    created_at: datetime


class StrategySignalEvaluate(BaseModel):
    source: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:-]{1,64}$",
    )


class StrategySignalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    strategy_version_id: int
    candle_id: int
    action: str
    fast_sma: Decimal
    slow_sma: Decimal
    previous_fast_sma: Decimal
    previous_slow_sma: Decimal
    evaluated_at: datetime
    reason: str
    created_at: datetime
