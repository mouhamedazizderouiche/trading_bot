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
    indicators: dict[str, Any] = Field(default_factory=dict)
    proposed_stop_loss: Decimal | None = None
    fast_sma: Decimal | None = None
    slow_sma: Decimal | None = None
    previous_fast_sma: Decimal | None = None
    previous_slow_sma: Decimal | None = None
    evaluated_at: datetime
    reason: str
    created_at: datetime


class StrategyParseRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class StrategyBacktestRequest(BaseModel):
    instrument: str = Field(
        default="XAUUSD",
        min_length=3,
        max_length=20,
        pattern=r"^[A-Za-z0-9_]+$",
    )
    timeframe: str = Field(default="H1", min_length=1, max_length=20)
    source: str = Field(
        default="mt5",
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:-]{1,64}$",
    )
    configuration: dict[str, Any]
    initial_equity: float = Field(default=10_000.0, gt=100.0, le=10_000_000.0)
    risk_per_trade_pct: float = Field(default=1.0, gt=0.05, le=10.0)
    spread_dollars: float = Field(default=0.25, ge=0.0, le=5.0)
    commission_per_oz: float = Field(default=0.05, ge=0.0, le=5.0)
    slippage_dollars: float = Field(default=0.05, ge=0.0, le=5.0)
    candle_limit: int = Field(default=500, ge=50, le=5000)
    use_benchmark_fallback: bool = Field(default=True)
