from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from app.domains.strategy.services.backtest_engine import (
    BacktestOptions,
    run_deterministic_backtest,
)
from app.domains.strategy.services.configuration import (
    STRATEGY_TYPE_EMA_RSI_ATR,
    STRATEGY_TYPE_ENGULFING_TRAP,
    STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
    STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
    STRATEGY_TYPE_SUPERTREND_MOMENTUM,
    describe_strategy_rules,
    validate_strategy_configuration,
)
from app.domains.strategy.services.xau_strategies import OHLCVCandle


_TIMEFRAME_MINUTES = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}


def generate_xauusd_benchmark_candles(
    timeframe: str = "H1",
    count: int = 360,
    seed: int = 42,
) -> list[OHLCVCandle]:
    """
    Deterministic synthetic XAUUSD OHLCV series with realistic gold volatility,
    mean-reverting sessions, liquidity sweeps, and directional trends.
    Used strictly as an offline benchmark sample when local DB candles are unavailable.
    """
    step_min = _TIMEFRAME_MINUTES.get(timeframe, 60)
    scale = math.sqrt(step_min / 60.0)
    base_time = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)

    # Deterministic LCG PRNG so benchmark results are 100% reproducible
    state = (seed * 1103515245 + 12345) & 0x7FFFFFFF

    def rand_unit() -> float:
        nonlocal state
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        return state / 0x7FFFFFFF

    candles: list[OHLCVCandle] = []
    price = 2640.0

    for i in range(count):
        ts = base_time + timedelta(minutes=i * step_min)
        # Multi-frequency gold cycle + trend drift + deterministic noise
        cycle = math.sin(i / 14.0) * 4.2 + math.cos(i / 37.0) * 7.5
        regime_drift = 0.28 * math.sin(i / 65.0)
        noise = (rand_unit() - 0.5) * 6.5 * scale

        # Periodic liquidity sweep spikes every ~19 bars
        sweep_shock = 0.0
        if i % 19 == 0:
            sweep_shock = (-1.0 if (i // 19) % 2 == 0 else 1.0) * 5.8 * scale
        elif i % 19 == 1:
            sweep_shock = (1.0 if (i // 19) % 2 == 0 else -1.0) * 7.2 * scale

        o = price
        delta = (cycle * 0.08 + regime_drift) * scale + noise + sweep_shock
        c = max(1800.0, o + delta)

        wick_up = abs(rand_unit() * 3.8 * scale) + (3.2 * scale if sweep_shock < 0 else 0.6 * scale)
        wick_dn = abs(rand_unit() * 3.8 * scale) + (3.2 * scale if sweep_shock > 0 else 0.6 * scale)
        h = max(o, c) + wick_up
        l = min(o, c) - wick_dn

        vol = round(850.0 + abs(delta) * 140.0 + rand_unit() * 420.0, 2)
        candles.append(
            OHLCVCandle(
                timestamp=ts,
                open=round(o, 2),
                high=round(h, 2),
                low=round(l, 2),
                close=round(c, 2),
                volume=vol,
            )
        )
        price = c

    return candles


DISCOVERY_TEMPLATES: list[dict[str, Any]] = [
    {
        "slug": "gold-volume-profile",
        "name": "Gold Volume Profile",
        "creator": "@xau_quant",
        "instrument": "XAUUSD",
        "timeframe": "H4",
        "category": "Reversal",
        "version": 1,
        "description": "Rolling Volume Profile (VAL/POC/VAH) liquidity sweep reversal with RSI exhaustion filter and ATR stop buffer tailored for XAUUSD swings.",
        "configuration": validate_strategy_configuration({
            "type": STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
            "lookback_bars": 42,
            "price_bins": 24,
            "value_area_pct": 0.7,
            "rsi_period": 14,
            "rsi_oversold_max": 48.0,
            "rsi_overbought_min": 52.0,
            "atr_period": 14,
            "atr_stop_mult": 1.4,
            "risk_reward": 2.2,
        }),
        "benchmark_seed": 101,
    },
    {
        "slug": "engulfing-trap",
        "name": "Engulfing Trap",
        "creator": "@xau_quant",
        "instrument": "XAUUSD",
        "timeframe": "M5",
        "category": "Reversal",
        "version": 1,
        "description": "Captures XAUUSD stop-hunt liquidity sweeps beyond recent swing highs/lows followed by a high-volume engulfing reversal bar.",
        "configuration": validate_strategy_configuration({
            "type": STRATEGY_TYPE_ENGULFING_TRAP,
            "swing_lookback": 12,
            "volume_lookback": 10,
            "volume_mult": 1.05,
            "atr_period": 14,
            "min_body_atr_ratio": 0.35,
            "atr_stop_mult": 1.3,
            "risk_reward": 2.1,
        }),
        "benchmark_seed": 202,
    },
    {
        "slug": "ema-rsi-atr-gold",
        "name": "EMA 20/50 + RSI + ATR Stop",
        "creator": "@xau_quant",
        "instrument": "XAUUSD",
        "timeframe": "H1",
        "category": "Trend",
        "version": 2,
        "description": "Momentum-filtered EMA crossover requiring RSI(14) directional confirmation and volatility-adjusted ATR(14) stop placement.",
        "configuration": validate_strategy_configuration({
            "type": STRATEGY_TYPE_EMA_RSI_ATR,
            "fast_ema": 20,
            "slow_ema": 50,
            "rsi_period": 14,
            "rsi_long_min": 52.0,
            "rsi_short_max": 48.0,
            "atr_period": 14,
            "atr_stop_mult": 1.5,
            "risk_reward": 2.0,
        }),
        "benchmark_seed": 303,
    },
    {
        "slug": "supertrend-momentum-gold",
        "name": "SuperTrend Momentum",
        "creator": "@xau_quant",
        "instrument": "XAUUSD",
        "timeframe": "M15",
        "category": "Trend",
        "version": 1,
        "description": "ATR SuperTrend directional flips aligned with a 100-bar trend EMA filter to ride intraday Gold breakout legs.",
        "configuration": validate_strategy_configuration({
            "type": STRATEGY_TYPE_SUPERTREND_MOMENTUM,
            "atr_period": 10,
            "atr_multiplier": 2.8,
            "trend_ema_period": 80,
            "risk_reward": 2.2,
        }),
        "benchmark_seed": 404,
    },
    {
        "slug": "sma-baseline-gold",
        "name": "SMA 10/30 Research Baseline",
        "creator": "@xau_platform",
        "instrument": "XAUUSD",
        "timeframe": "M5",
        "category": "Trend",
        "version": 1,
        "description": "Original platform baseline SMA 10/30 crossover evaluated on completed candles with deterministic ATR risk management.",
        "configuration": validate_strategy_configuration({
            "type": STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
            "fast_period": 10,
            "slow_period": 30,
        }),
        "benchmark_seed": 505,
    },
]


@lru_cache(maxsize=1)
def get_discovery_catalog() -> list[dict[str, Any]]:
    """Return all Discovery templates with deterministically computed benchmark backtests."""
    items: list[dict[str, Any]] = []
    for tpl in DISCOVERY_TEMPLATES:
        candles = generate_xauusd_benchmark_candles(
            timeframe=tpl["timeframe"],
            count=360,
            seed=tpl["benchmark_seed"],
        )
        bt = run_deterministic_backtest(
            configuration=tpl["configuration"],
            candles=candles,
            instrument=tpl["instrument"],
            timeframe=tpl["timeframe"],
            options=BacktestOptions(),
            data_mode="benchmark_sample",
            source="xau_benchmark",
        )
        items.append({
            "slug": tpl["slug"],
            "name": tpl["name"],
            "creator": tpl["creator"],
            "instrument": tpl["instrument"],
            "timeframe": tpl["timeframe"],
            "category": tpl["category"],
            "version": tpl["version"],
            "description": tpl["description"],
            "configuration": tpl["configuration"],
            "rules": describe_strategy_rules(tpl["configuration"]),
            "benchmark_metrics": bt["metrics"],
            "benchmark_equity_curve": bt["equity_curve"],
            "data_mode": "benchmark_sample",
        })
    return items
