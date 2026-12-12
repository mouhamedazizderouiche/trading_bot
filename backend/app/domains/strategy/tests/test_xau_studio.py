import unittest
from datetime import datetime, timedelta, timezone

from app.domains.strategy.services.backtest_engine import (
    BacktestOptions,
    run_deterministic_backtest,
)
from app.domains.strategy.services.configuration import (
    STRATEGY_TYPE_EMA_RSI_ATR,
    STRATEGY_TYPE_ENGULFING_TRAP,
    STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
    STRATEGY_TYPE_SUPERTREND_MOMENTUM,
    StrategyConfigurationError,
    describe_strategy_rules,
    required_candles_for_configuration,
    validate_strategy_configuration,
)
from app.domains.strategy.services.discovery_catalog import (
    generate_xauusd_benchmark_candles,
    get_discovery_catalog,
)
from app.domains.strategy.services.rule_parser import parse_prompt_to_strategy
from app.domains.strategy.services.signal_evaluator import SignalAction
from app.domains.strategy.services.xau_strategies import (
    OHLCVCandle,
    evaluate_strategy_candles,
)


class XauStudioStrategyTests(unittest.TestCase):
    def test_validate_gold_volume_profile_configuration(self):
        cfg = {
            "type": STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
            "lookback_bars": 48,
            "price_bins": 24,
            "value_area_pct": 0.7,
            "rsi_period": 14,
            "rsi_oversold_max": 45.0,
            "rsi_overbought_min": 55.0,
            "atr_period": 14,
            "atr_stop_mult": 1.5,
            "risk_reward": 2.2,
        }
        validated = validate_strategy_configuration(cfg)
        self.assertEqual(validated["type"], STRATEGY_TYPE_GOLD_VOLUME_PROFILE)
        self.assertGreaterEqual(required_candles_for_configuration(validated), 50)
        rules = describe_strategy_rules(validated)
        self.assertIn("entries", rules)
        self.assertIn("exits", rules)
        self.assertIn("risk_and_sizing", rules)
        self.assertIn("filters", rules)

    def test_rejects_invalid_gold_volume_profile_rsi_thresholds(self):
        cfg = {
            "type": STRATEGY_TYPE_GOLD_VOLUME_PROFILE,
            "lookback_bars": 48,
            "price_bins": 24,
            "value_area_pct": 0.7,
            "rsi_period": 14,
            "rsi_oversold_max": 55.0,
            "rsi_overbought_min": 50.0,
            "atr_period": 14,
            "atr_stop_mult": 1.5,
            "risk_reward": 2.2,
        }
        with self.assertRaises(StrategyConfigurationError):
            validate_strategy_configuration(cfg)

    def test_engulfing_trap_detects_bullish_sweep_and_engulf(self):
        cfg = {
            "type": STRATEGY_TYPE_ENGULFING_TRAP,
            "swing_lookback": 8,
            "volume_lookback": 8,
            "volume_mult": 1.1,
            "atr_period": 10,
            "min_body_atr_ratio": 0.3,
            "atr_stop_mult": 1.2,
            "risk_reward": 2.0,
        }
        base = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
        candles = []
        for i in range(18):
            ts = base + timedelta(minutes=5 * i)
            candles.append(
                OHLCVCandle(
                    timestamp=ts,
                    open=2650.0 + (i % 2),
                    high=2653.0,
                    low=2648.0,
                    close=2651.0 - (i % 2),
                    volume=500.0,
                )
            )
        # Prior candle sweeps below swing low (2648.0) and closes bearish
        candles.append(
            OHLCVCandle(
                timestamp=base + timedelta(minutes=5 * 18),
                open=2649.5,
                high=2650.0,
                low=2644.0,
                close=2647.5,
                volume=600.0,
            )
        )
        # Current candle bullishly engulfs prior body on strong volume
        candles.append(
            OHLCVCandle(
                timestamp=base + timedelta(minutes=5 * 19),
                open=2647.0,
                high=2654.0,
                low=2646.8,
                close=2653.5,
                volume=1200.0,
            )
        )

        signal = evaluate_strategy_candles(
            strategy_id=1,
            strategy_version=1,
            instrument="XAUUSD",
            configuration=cfg,
            candles=candles,
            evaluated_at=candles[-1].timestamp,
        )
        self.assertEqual(signal.action, SignalAction.BUY)
        self.assertIsNotNone(signal.proposed_stop_loss)
        self.assertIsNotNone(signal.proposed_take_profit)
        self.assertLess(float(signal.proposed_stop_loss), 2653.5)
        self.assertGreater(float(signal.proposed_take_profit), 2653.5)

    def test_deterministic_backtest_runs_for_all_discovery_strategies(self):
        catalog = get_discovery_catalog()
        self.assertGreaterEqual(len(catalog), 5)
        slugs = {item["slug"] for item in catalog}
        self.assertIn("gold-volume-profile", slugs)
        self.assertIn("engulfing-trap", slugs)
        self.assertIn("ema-rsi-atr-gold", slugs)
        self.assertIn("supertrend-momentum-gold", slugs)

        for item in catalog:
            metrics = item["benchmark_metrics"]
            self.assertIn("realized_pnl", metrics)
            self.assertIn("win_rate_pct", metrics)
            self.assertIn("total_trades", metrics)
            self.assertIn("profit_factor", metrics)
            self.assertGreater(len(item["benchmark_equity_curve"]), 10)

    def test_backtest_is_strictly_deterministic(self):
        candles = generate_xauusd_benchmark_candles(timeframe="H1", count=260, seed=77)
        cfg = {
            "type": STRATEGY_TYPE_EMA_RSI_ATR,
            "fast_ema": 12,
            "slow_ema": 26,
            "rsi_period": 14,
            "rsi_long_min": 50.0,
            "rsi_short_max": 50.0,
            "atr_period": 14,
            "atr_stop_mult": 1.5,
            "risk_reward": 2.0,
        }
        run1 = run_deterministic_backtest(
            configuration=cfg,
            candles=candles,
            options=BacktestOptions(initial_equity=10_000.0),
        )
        run2 = run_deterministic_backtest(
            configuration=cfg,
            candles=candles,
            options=BacktestOptions(initial_equity=10_000.0),
        )
        self.assertEqual(run1["metrics"], run2["metrics"])
        self.assertEqual(run1["trades"], run2["trades"])

    def test_prompt_parser_maps_natural_language_to_valid_configs(self):
        gvp = parse_prompt_to_strategy(
            "Build a Gold Volume Profile reversal on H4 with 48 bar lookback and 1.5x ATR stop 2.5R target"
        )
        self.assertEqual(gvp["configuration"]["type"], STRATEGY_TYPE_GOLD_VOLUME_PROFILE)
        self.assertEqual(gvp["timeframe"], "H4")
        self.assertEqual(gvp["configuration"]["lookback_bars"], 48)
        self.assertEqual(gvp["configuration"]["risk_reward"], 2.5)

        trap = parse_prompt_to_strategy(
            "Engulfing trap on M5 with 14 bar swing and 1.2x volume"
        )
        self.assertEqual(trap["configuration"]["type"], STRATEGY_TYPE_ENGULFING_TRAP)
        self.assertEqual(trap["timeframe"], "M5")
        self.assertEqual(trap["configuration"]["swing_lookback"], 14)

        st = parse_prompt_to_strategy(
            "SuperTrend ATR(12) 3.2x multiplier with EMA 120 on M15"
        )
        self.assertEqual(st["configuration"]["type"], STRATEGY_TYPE_SUPERTREND_MOMENTUM)
        self.assertEqual(st["timeframe"], "M15")


if __name__ == "__main__":
    unittest.main()
