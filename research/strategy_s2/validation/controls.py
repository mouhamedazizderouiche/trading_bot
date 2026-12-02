"""Null controls: Random-entry control and Direction placebo (fixed seed 20261128)."""

from __future__ import annotations

from decimal import Decimal
import random

from research.strategy_s2.types import Candle, Signal


def make_direction_placebo_signals(
    candles: list[Candle],
    original_signals: list[Signal],
) -> list[Signal]:
    """Flip BUY <-> SELL at the exact same entry timestamps with symmetric stop distance."""
    flipped: list[Signal] = []
    for c, s in zip(candles, original_signals):
        if s.side == "HOLD" or s.proposed_stop_loss is None:
            flipped.append(s)
            continue
        dist = abs(c.close - s.proposed_stop_loss)
        if s.side == "BUY":
            flipped.append(
                Signal(
                    strategy_id=f"{s.strategy_id}__placebo_flip",
                    candle_epoch_sec=s.candle_epoch_sec,
                    timestamp_utc=s.timestamp_utc,
                    side="SELL",
                    proposed_stop_loss=c.close + dist,
                    rationale="direction_placebo_flip",
                )
            )
        else:
            flipped.append(
                Signal(
                    strategy_id=f"{s.strategy_id}__placebo_flip",
                    candle_epoch_sec=s.candle_epoch_sec,
                    timestamp_utc=s.timestamp_utc,
                    side="BUY",
                    proposed_stop_loss=max(Decimal("0.01"), c.close - dist),
                    rationale="direction_placebo_flip",
                )
            )
    return flipped


def make_random_entry_signals(
    candles: list[Candle],
    target_count: int,
    median_stop_distance: Decimal,
    *,
    seed: int = 20261128,
) -> list[Signal]:
    """Generate uniformly random BUY/SELL entries matching target_count (fixed seed)."""
    rng = random.Random(seed)
    n = len(candles)
    chosen = set(rng.sample(range(n), min(target_count, n))) if target_count > 0 and n > 0 else set()
    out: list[Signal] = []
    for i, c in enumerate(candles):
        if i in chosen:
            side = "BUY" if rng.random() < 0.5 else "SELL"
            stop = (c.close - median_stop_distance) if side == "BUY" else (c.close + median_stop_distance)
            out.append(
                Signal(
                    strategy_id="random_entry_control",
                    candle_epoch_sec=c.epoch_sec,
                    timestamp_utc=c.timestamp_utc,
                    side=side,  # type: ignore[arg-type]
                    proposed_stop_loss=max(Decimal("0.01"), stop),
                    rationale="random_entry_control",
                )
            )
        else:
            out.append(Signal("random_entry_control", c.epoch_sec, c.timestamp_utc, "HOLD", None, "hold"))
    return out
