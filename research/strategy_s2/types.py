"""Core immutable domain types for Stage S2 (Decimal discipline throughout)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

Side = Literal["BUY", "SELL", "HOLD"]
PartitionName = Literal["training", "validation", "out_of_sample"]
ExitReason = Literal[
    "STOP_LOSS",
    "TAKE_PROFIT",
    "TRAILING_STOP",
    "TIME_STOP",
    "OPPOSITE_SIGNAL",
    "CALENDAR_CLOSE",
    "GAP_INTERRUPTED",
]
RegimeState = Literal[
    "TREND_UP",
    "TREND_DOWN",
    "RANGE",
    "VOLATILE_EXPANSION",
    "NO_CLEAR_REGIME",
    "INSUFFICIENT_WARMUP",
]


@dataclass(frozen=True, slots=True)
class SymbolSpec:
    """MT5 symbol contract metadata (Amendment A1: fail loudly if XAUUSD point != 0.01)."""

    symbol: str
    point_size: Decimal
    digits: int
    contract_size: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.point_size, Decimal) or self.point_size <= 0:
            raise ValueError("point_size must be a positive Decimal")
        if not isinstance(self.contract_size, Decimal) or self.contract_size <= 0:
            raise ValueError("contract_size must be a positive Decimal")
        if self.symbol.upper().startswith("XAUUSD"):
            if self.point_size != Decimal("0.01") or self.digits != 2:
                raise ValueError(
                    f"XAUUSD symbol spec assertion failed: expected point_size=0.01 and "
                    f"digits=2, got point_size={self.point_size}, digits={self.digits}"
                )

    def points_to_price(self, points: Decimal | int) -> Decimal:
        return Decimal(points) * self.point_size


DEFAULT_XAUUSD_SPEC = SymbolSpec(
    symbol="XAUUSD",
    point_size=Decimal("0.01"),
    digits=2,
    contract_size=Decimal("100"),
)


@dataclass(frozen=True, slots=True)
class Candle:
    """Single completed M5 OHLCV candle (UTC, Decimal prices, CSV spread_points excluded from costs)."""

    epoch_sec: int
    timestamp_utc: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    tick_volume: int
    segment_id: int

    def __post_init__(self) -> None:
        if self.timestamp_utc.tzinfo is None or self.timestamp_utc.utcoffset() is None:
            raise ValueError("Candle timestamp_utc must be timezone-aware UTC")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("Invalid OHLC: high < max(open, close, low)")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("Invalid OHLC: low > min(open, close, high)")


@dataclass(frozen=True, slots=True)
class Signal:
    """Signal-only output from a strategy on completed candle t (earliest fill: t+1 open)."""

    strategy_id: str
    candle_epoch_sec: int
    timestamp_utc: datetime
    side: Side
    proposed_stop_loss: Decimal | None
    rationale: str
    indicator_snapshot: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.side in ("BUY", "SELL") and (
            self.proposed_stop_loss is None or self.proposed_stop_loss <= 0
        ):
            raise ValueError("Directional signal MUST include a positive proposed_stop_loss")


@dataclass(frozen=True, slots=True)
class TradeRecord:
    """Simulated trade outcome normalized in R units (estimated risk, never maximum loss)."""

    trade_id: int
    strategy_id: str
    side: Literal["BUY", "SELL"]
    signal_epoch_sec: int
    entry_epoch_sec: int
    exit_epoch_sec: int
    entry_fill_price: Decimal
    original_stop_loss: Decimal
    final_stop_loss: Decimal
    exit_fill_price: Decimal
    initial_risk_price: Decimal
    partial_taken: bool
    gross_r: Decimal
    cost_r: Decimal
    net_r: Decimal
    exit_reason: ExitReason
    bars_held: int
    segment_id: int
    cost_tier_points: int
    is_scratch: bool


@dataclass(frozen=True, slots=True)
class RegimeSnapshot:
    """Causal deterministic market regime snapshot computed strictly from candles <= t."""

    epoch_sec: int
    timestamp_utc: datetime
    atr_points: Decimal
    atr_percentile_100: Decimal
    adx_14: Decimal
    trend_efficiency_20: Decimal
    ema_slope_points: Decimal
    regime_state: RegimeState
    session_utc: str
    spread_state: str
    scheduled_news_window: bool
    calendar_source: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return {
            "epoch_sec": self.epoch_sec,
            "timestamp_utc": self.timestamp_utc.astimezone(timezone.utc).isoformat(),
            "atr_points": str(self.atr_points),
            "atr_percentile_100": str(self.atr_percentile_100),
            "adx_14": str(self.adx_14),
            "trend_efficiency_20": str(self.trend_efficiency_20),
            "ema_slope_points": str(self.ema_slope_points),
            "regime_state": self.regime_state,
            "session_utc": self.session_utc,
            "spread_state": self.spread_state,
            "scheduled_news_window": self.scheduled_news_window,
            "calendar_source": self.calendar_source,
        }


@dataclass(frozen=True, slots=True)
class AdvisorOutput:
    """Schema-validated recommendation output (never auto-applied)."""

    strategy_id: str
    rationale: str
    confidence: Decimal
    evidence_refs: tuple[str, ...]
    risk_flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RecommendationRecord:
    """Append-only recommendation record with mandatory expiry (Amendment A9)."""

    recommendation_id: str
    timestamp_utc: datetime
    expires_at_utc: datetime
    source: Literal["rule_selector", "llm_advisor", "fallback_rule_selector"]
    model: str
    model_version: str
    inputs_sha256: str
    output: AdvisorOutput
    user_decision: Literal["PENDING", "ACCEPTED", "REJECTED", "EXPIRED"] = "PENDING"
    decision_actor: str | None = None
    decision_timestamp_utc: datetime | None = None
