from typing import Any


STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER = "moving_average_crossover"
STRATEGY_TYPE_GOLD_VOLUME_PROFILE = "gold_volume_profile"
STRATEGY_TYPE_ENGULFING_TRAP = "engulfing_trap"
STRATEGY_TYPE_EMA_RSI_ATR = "ema_rsi_atr"
STRATEGY_TYPE_SUPERTREND_MOMENTUM = "supertrend_momentum"

SUPPORTED_STRATEGY_TYPES = frozenset({
    STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
    STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
    STRATEGY_TYPE_ENGULFING_TRAP,
    STRATEGY_TYPE_EMA_RSI_ATR,
    STRATEGY_TYPE_SUPERTREND_MOMENTUM,
})

MAX_MOVING_AVERAGE_PERIOD = 10_000

_MA_ALLOWED_KEYS = frozenset({
    "type",
    "fast_period",
    "slow_period",
})

_GVP_ALLOWED_KEYS = frozenset({
    "type",
    "lookback_bars",
    "price_bins",
    "value_area_pct",
    "rsi_period",
    "rsi_oversold_max",
    "rsi_overbought_min",
    "atr_period",
    "atr_stop_mult",
    "risk_reward",
})

_ENGULFING_TRAP_ALLOWED_KEYS = frozenset({
    "type",
    "swing_lookback",
    "volume_lookback",
    "volume_mult",
    "atr_period",
    "min_body_atr_ratio",
    "atr_stop_mult",
    "risk_reward",
})

_EMA_RSI_ATR_ALLOWED_KEYS = frozenset({
    "type",
    "fast_ema",
    "slow_ema",
    "rsi_period",
    "rsi_long_min",
    "rsi_short_max",
    "atr_period",
    "atr_stop_mult",
    "risk_reward",
})

_SUPERTREND_ALLOWED_KEYS = frozenset({
    "type",
    "atr_period",
    "atr_multiplier",
    "trend_ema_period",
    "risk_reward",
})


class StrategyConfigurationError(ValueError):
    """Raised when a strategy configuration is invalid."""


def _require_int_in_range(
    config: dict[str, Any],
    key: str,
    minimum: int,
    maximum: int,
) -> int:
    value = config[key]
    if type(value) is not int:
        raise StrategyConfigurationError(f"{key} must be an integer")
    if not minimum <= value <= maximum:
        raise StrategyConfigurationError(
            f"{key} must be between {minimum} and {maximum}"
        )
    return value


def _require_number_in_range(
    config: dict[str, Any],
    key: str,
    minimum: float,
    maximum: float,
) -> float:
    value = config[key]
    if type(value) not in (int, float):
        raise StrategyConfigurationError(f"{key} must be a number")
    numeric = float(value)
    if not minimum <= numeric <= maximum:
        raise StrategyConfigurationError(
            f"{key} must be between {minimum} and {maximum}"
        )
    return numeric


def validate_strategy_configuration(
    configuration: dict[str, Any],
) -> dict[str, Any]:
    """Validate and return a defensive copy of a supported strategy config."""
    if not isinstance(configuration, dict):
        raise StrategyConfigurationError(
            "Configuration must be a JSON object"
        )

    if "type" not in configuration:
        raise StrategyConfigurationError(
            "Configuration must contain a strategy type"
        )

    strategy_type = configuration["type"]
    if type(strategy_type) is not str or strategy_type not in SUPPORTED_STRATEGY_TYPES:
        raise StrategyConfigurationError("Unsupported strategy type")

    if strategy_type == STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER:
        if set(configuration) != _MA_ALLOWED_KEYS:
            raise StrategyConfigurationError(
                "Configuration must contain exactly type, fast_period, "
                "and slow_period"
            )

        fast_period = configuration["fast_period"]
        slow_period = configuration["slow_period"]

        # Exact type checks intentionally reject bool and numeric coercion.
        if type(fast_period) is not int or type(slow_period) is not int:
            raise StrategyConfigurationError(
                "Moving average periods must be integers"
            )

        if not 1 <= fast_period <= MAX_MOVING_AVERAGE_PERIOD:
            raise StrategyConfigurationError(
                "fast_period must be between 1 and 10000"
            )

        if not 1 <= slow_period <= MAX_MOVING_AVERAGE_PERIOD:
            raise StrategyConfigurationError(
                "slow_period must be between 1 and 10000"
            )

        if fast_period >= slow_period:
            raise StrategyConfigurationError(
                "slow_period must be greater than fast_period"
            )

        return {
            "type": strategy_type,
            "fast_period": fast_period,
            "slow_period": slow_period,
        }

    if strategy_type == STRATEGY_TYPE_GOLD_VOLUME_PROFILE:
        if set(configuration) != _GVP_ALLOWED_KEYS:
            raise StrategyConfigurationError(
                "gold_volume_profile configuration keys mismatch"
            )
        lookback_bars = _require_int_in_range(configuration, "lookback_bars", 12, 500)
        price_bins = _require_int_in_range(configuration, "price_bins", 8, 100)
        value_area_pct = _require_number_in_range(configuration, "value_area_pct", 0.5, 0.9)
        rsi_period = _require_int_in_range(configuration, "rsi_period", 5, 50)
        rsi_oversold_max = _require_number_in_range(configuration, "rsi_oversold_max", 20.0, 55.0)
        rsi_overbought_min = _require_number_in_range(configuration, "rsi_overbought_min", 45.0, 85.0)
        if rsi_oversold_max >= rsi_overbought_min:
            raise StrategyConfigurationError(
                "rsi_oversold_max must be less than rsi_overbought_min"
            )
        atr_period = _require_int_in_range(configuration, "atr_period", 5, 50)
        atr_stop_mult = _require_number_in_range(configuration, "atr_stop_mult", 0.5, 5.0)
        risk_reward = _require_number_in_range(configuration, "risk_reward", 1.0, 6.0)
        return {
            "type": strategy_type,
            "lookback_bars": lookback_bars,
            "price_bins": price_bins,
            "value_area_pct": round(value_area_pct, 4),
            "rsi_period": rsi_period,
            "rsi_oversold_max": round(rsi_oversold_max, 2),
            "rsi_overbought_min": round(rsi_overbought_min, 2),
            "atr_period": atr_period,
            "atr_stop_mult": round(atr_stop_mult, 4),
            "risk_reward": round(risk_reward, 4),
        }

    if strategy_type == STRATEGY_TYPE_ENGULFING_TRAP:
        if set(configuration) != _ENGULFING_TRAP_ALLOWED_KEYS:
            raise StrategyConfigurationError(
                "engulfing_trap configuration keys mismatch"
            )
        swing_lookback = _require_int_in_range(configuration, "swing_lookback", 5, 100)
        volume_lookback = _require_int_in_range(configuration, "volume_lookback", 5, 100)
        volume_mult = _require_number_in_range(configuration, "volume_mult", 0.5, 5.0)
        atr_period = _require_int_in_range(configuration, "atr_period", 5, 50)
        min_body_atr_ratio = _require_number_in_range(configuration, "min_body_atr_ratio", 0.1, 3.0)
        atr_stop_mult = _require_number_in_range(configuration, "atr_stop_mult", 0.5, 5.0)
        risk_reward = _require_number_in_range(configuration, "risk_reward", 1.0, 6.0)
        return {
            "type": strategy_type,
            "swing_lookback": swing_lookback,
            "volume_lookback": volume_lookback,
            "volume_mult": round(volume_mult, 4),
            "atr_period": atr_period,
            "min_body_atr_ratio": round(min_body_atr_ratio, 4),
            "atr_stop_mult": round(atr_stop_mult, 4),
            "risk_reward": round(risk_reward, 4),
        }

    if strategy_type == STRATEGY_TYPE_EMA_RSI_ATR:
        if set(configuration) != _EMA_RSI_ATR_ALLOWED_KEYS:
            raise StrategyConfigurationError(
                "ema_rsi_atr configuration keys mismatch"
            )
        fast_ema = _require_int_in_range(configuration, "fast_ema", 2, 500)
        slow_ema = _require_int_in_range(configuration, "slow_ema", 3, 1000)
        if fast_ema >= slow_ema:
            raise StrategyConfigurationError("slow_ema must be greater than fast_ema")
        rsi_period = _require_int_in_range(configuration, "rsi_period", 5, 50)
        rsi_long_min = _require_number_in_range(configuration, "rsi_long_min", 40.0, 75.0)
        rsi_short_max = _require_number_in_range(configuration, "rsi_short_max", 25.0, 60.0)
        atr_period = _require_int_in_range(configuration, "atr_period", 5, 50)
        atr_stop_mult = _require_number_in_range(configuration, "atr_stop_mult", 0.5, 5.0)
        risk_reward = _require_number_in_range(configuration, "risk_reward", 1.0, 6.0)
        return {
            "type": strategy_type,
            "fast_ema": fast_ema,
            "slow_ema": slow_ema,
            "rsi_period": rsi_period,
            "rsi_long_min": round(rsi_long_min, 2),
            "rsi_short_max": round(rsi_short_max, 2),
            "atr_period": atr_period,
            "atr_stop_mult": round(atr_stop_mult, 4),
            "risk_reward": round(risk_reward, 4),
        }

    if strategy_type == STRATEGY_TYPE_SUPERTREND_MOMENTUM:
        if set(configuration) != _SUPERTREND_ALLOWED_KEYS:
            raise StrategyConfigurationError(
                "supertrend_momentum configuration keys mismatch"
            )
        atr_period = _require_int_in_range(configuration, "atr_period", 5, 50)
        atr_multiplier = _require_number_in_range(configuration, "atr_multiplier", 1.0, 6.0)
        trend_ema_period = _require_int_in_range(configuration, "trend_ema_period", 10, 500)
        risk_reward = _require_number_in_range(configuration, "risk_reward", 1.0, 6.0)
        return {
            "type": strategy_type,
            "atr_period": atr_period,
            "atr_multiplier": round(atr_multiplier, 4),
            "trend_ema_period": trend_ema_period,
            "risk_reward": round(risk_reward, 4),
        }

    raise StrategyConfigurationError("Unsupported strategy type")


def required_candles_for_configuration(configuration: dict[str, Any]) -> int:
    """Return the minimum number of completed candles required to evaluate a config."""
    validated = validate_strategy_configuration(configuration)
    strategy_type = validated["type"]

    if strategy_type == STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER:
        return validated["slow_period"] + 1

    if strategy_type == STRATEGY_TYPE_GOLD_VOLUME_PROFILE:
        return max(
            validated["lookback_bars"] + 2,
            validated["rsi_period"] + 2,
            validated["atr_period"] + 2,
        )

    if strategy_type == STRATEGY_TYPE_ENGULFING_TRAP:
        return max(
            validated["swing_lookback"] + 3,
            validated["volume_lookback"] + 2,
            validated["atr_period"] + 2,
        )

    if strategy_type == STRATEGY_TYPE_EMA_RSI_ATR:
        return max(
            validated["slow_ema"] + 2,
            validated["rsi_period"] + 2,
            validated["atr_period"] + 2,
        )

    if strategy_type == STRATEGY_TYPE_SUPERTREND_MOMENTUM:
        return max(
            validated["trend_ema_period"] + 2,
            validated["atr_period"] + 3,
        )

    raise StrategyConfigurationError("Unsupported strategy type")


def describe_strategy_rules(configuration: dict[str, Any]) -> dict[str, list[str]]:
    """Return CandleStack-style 4-category plain-English rules for any validated config."""
    cfg = validate_strategy_configuration(configuration)
    strategy_type = cfg["type"]

    if strategy_type == STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER:
        return {
            "entries": [
                f"BUY when SMA({cfg['fast_period']}) crosses above SMA({cfg['slow_period']}) on a completed candle.",
                f"SELL when SMA({cfg['fast_period']}) crosses below SMA({cfg['slow_period']}) on a completed candle.",
            ],
            "exits": [
                "Exit on opposite moving-average crossover or stop-loss / take-profit hit.",
            ],
            "risk_and_sizing": [
                "Fixed fractional risk per trade with deterministic ATR-derived protective stop during backtesting.",
            ],
            "filters": [
                "Evaluates completed OHLCV candles only; never repaints intrabar.",
            ],
        }

    if strategy_type == STRATEGY_TYPE_GOLD_VOLUME_PROFILE:
        va_pct = int(round(cfg["value_area_pct"] * 100))
        return {
            "entries": [
                f"Compute rolling {cfg['lookback_bars']}-bar Volume Profile across {cfg['price_bins']} price bins ({va_pct}% Value Area: VAL, POC, VAH).",
                f"BUY reversal when candle sweeps below VAL and closes back above VAL with bullish body and RSI({cfg['rsi_period']}) <= {cfg['rsi_oversold_max']}.",
                f"SELL reversal when candle sweeps above VAH and closes back below VAH with bearish body and RSI({cfg['rsi_period']}) >= {cfg['rsi_overbought_min']}.",
            ],
            "exits": [
                f"Initial stop loss placed beyond sweep extreme buffered by {cfg['atr_stop_mult']}x ATR({cfg['atr_period']}).",
                f"Take profit targeted at {cfg['risk_reward']}R (or mean-reversion toward POC/opposite value area).",
            ],
            "risk_and_sizing": [
                "Position size calculated dynamically from equity risk % divided by stop distance.",
                "Single active position at a time; includes spread, commission, and slippage deductions.",
            ],
            "filters": [
                "Completed candles only; requires non-zero price range across lookback window.",
                f"Momentum exhaustion filter via RSI({cfg['rsi_period']}).",
            ],
        }

    if strategy_type == STRATEGY_TYPE_ENGULFING_TRAP:
        return {
            "entries": [
                f"BUY trap when prior candle sweeps below the {cfg['swing_lookback']}-bar swing low and current candle prints a bullish engulfing close above prior open.",
                f"SELL trap when prior candle sweeps above the {cfg['swing_lookback']}-bar swing high and current candle prints a bearish engulfing close below prior open.",
            ],
            "exits": [
                f"Protective stop placed beyond the trap sweep wick using {cfg['atr_stop_mult']}x ATR({cfg['atr_period']}).",
                f"Take profit set at {cfg['risk_reward']}R fixed risk-reward multiple.",
            ],
            "risk_and_sizing": [
                "Risk-normalized position sizing per trade with deterministic cost modeling.",
                "Maximum 1 concurrent open trade.",
            ],
            "filters": [
                f"Engulfing candle body must be >= {cfg['min_body_atr_ratio']}x ATR({cfg['atr_period']}).",
                f"Volume must be >= {cfg['volume_mult']}x the {cfg['volume_lookback']}-bar average volume (when volume data is present).",
            ],
        }

    if strategy_type == STRATEGY_TYPE_EMA_RSI_ATR:
        return {
            "entries": [
                f"BUY when EMA({cfg['fast_ema']}) crosses above EMA({cfg['slow_ema']}) while RSI({cfg['rsi_period']}) >= {cfg['rsi_long_min']}.",
                f"SELL when EMA({cfg['fast_ema']}) crosses below EMA({cfg['slow_ema']}) while RSI({cfg['rsi_period']}) <= {cfg['rsi_short_max']}.",
            ],
            "exits": [
                f"Initial stop loss at {cfg['atr_stop_mult']}x ATR({cfg['atr_period']}) from entry.",
                f"Take profit at {cfg['risk_reward']}R or exit on opposite EMA crossover.",
            ],
            "risk_and_sizing": [
                "Fixed percentage risk per trade scaled by ATR stop distance.",
                "Accounts for broker spread, commission, and slippage.",
            ],
            "filters": [
                f"Momentum regime confirmation via RSI({cfg['rsi_period']}).",
                "Evaluated strictly on closed candles.",
            ],
        }

    if strategy_type == STRATEGY_TYPE_SUPERTREND_MOMENTUM:
        return {
            "entries": [
                f"BUY when SuperTrend({cfg['atr_period']}, {cfg['atr_multiplier']}x) flips bullish and close > EMA({cfg['trend_ema_period']}).",
                f"SELL when SuperTrend({cfg['atr_period']}, {cfg['atr_multiplier']}x) flips bearish and close < EMA({cfg['trend_ema_period']}).",
            ],
            "exits": [
                "Stop loss anchored to the active SuperTrend band.",
                f"Take profit at {cfg['risk_reward']}R or exit on SuperTrend direction flip.",
            ],
            "risk_and_sizing": [
                "Dynamic volatility sizing using SuperTrend stop distance.",
                "One open position at a time with full execution cost accounting.",
            ],
            "filters": [
                f"Higher-structure directional bias via EMA({cfg['trend_ema_period']}).",
                "Completed candles only.",
            ],
        }

    raise StrategyConfigurationError("Unsupported strategy type")
