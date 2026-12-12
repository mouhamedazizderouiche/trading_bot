import unittest
from decimal import Decimal

from app.domains.execution.services.position_calculator import (
    PositionCalculationError,
    calculate_breakeven_stop_price,
    calculate_realized_pnl,
    calculate_remaining_risk,
    validate_monotonic_stop_move,
)


class PositionCalculatorTests(unittest.TestCase):

    def calculate_pnl(self, **overrides):
        arguments = {
            "side": "buy",
            "entry_price": Decimal("2650"),
            "execution_price": Decimal("2660"),
            "volume": Decimal("0.10"),
            "contract_size": Decimal("100"),
            "quote_to_account_rate": Decimal("1"),
        }
        arguments.update(overrides)
        return calculate_realized_pnl(**arguments)

    def calculate_risk(self, **overrides):
        arguments = {
            "side": "buy",
            "entry_price": Decimal("2650"),
            "current_stop_loss": Decimal("2640"),
            "remaining_volume": Decimal("0.10"),
            "contract_size": Decimal("100"),
            "quote_to_account_rate": Decimal("1"),
            "estimated_exit_cost_per_lot": Decimal("2"),
        }
        arguments.update(overrides)
        return calculate_remaining_risk(**arguments)

    def test_calculates_buy_profit(self):
        self.assertEqual(self.calculate_pnl(), Decimal("100.00"))

    def test_calculates_buy_loss(self):
        result = self.calculate_pnl(
            execution_price=Decimal("2640"),
        )
        self.assertEqual(result, Decimal("-100.00"))

    def test_calculates_sell_profit(self):
        result = self.calculate_pnl(
            side="sell",
            entry_price=Decimal("2650"),
            execution_price=Decimal("2640"),
        )
        self.assertEqual(result, Decimal("100.00"))

    def test_calculates_sell_loss(self):
        result = self.calculate_pnl(
            side="sell",
            entry_price=Decimal("2650"),
            execution_price=Decimal("2660"),
        )
        self.assertEqual(result, Decimal("-100.00"))

    def test_converts_realized_pnl_to_account_currency(self):
        result = self.calculate_pnl(
            quote_to_account_rate=Decimal("0.92"),
        )
        self.assertEqual(result, Decimal("92.0000"))

    def test_calculates_buy_remaining_price_risk_and_cost_reserve(self):
        result = self.calculate_risk()

        self.assertEqual(result.price_risk, Decimal("100.00"))
        self.assertEqual(result.locked_profit, Decimal("0"))
        self.assertEqual(
            result.estimated_exit_cost_reserve,
            Decimal("0.20"),
        )
        self.assertEqual(result.total_risk, Decimal("100.20"))

    def test_calculates_sell_remaining_price_risk(self):
        result = self.calculate_risk(
            side="sell",
            entry_price=Decimal("2650"),
            current_stop_loss=Decimal("2660"),
        )
        self.assertEqual(result.price_risk, Decimal("100.00"))
        self.assertEqual(result.locked_profit, Decimal("0"))

    def test_break_even_stop_has_zero_price_risk(self):
        result = self.calculate_risk(
            current_stop_loss=Decimal("2650"),
        )
        self.assertEqual(result.price_risk, Decimal("0"))
        self.assertEqual(result.locked_profit, Decimal("0"))
        self.assertEqual(result.total_risk, Decimal("0.20"))

    def test_buy_profit_lock_reports_locked_profit_separately(self):
        result = self.calculate_risk(
            current_stop_loss=Decimal("2660"),
        )
        self.assertEqual(result.price_risk, Decimal("0"))
        self.assertEqual(result.locked_profit, Decimal("100.00"))
        self.assertEqual(result.total_risk, Decimal("0.20"))

    def test_sell_profit_lock_reports_locked_profit_separately(self):
        result = self.calculate_risk(
            side="sell",
            current_stop_loss=Decimal("2640"),
        )
        self.assertEqual(result.price_risk, Decimal("0"))
        self.assertEqual(result.locked_profit, Decimal("100.00"))

    def test_zero_remaining_volume_has_zero_risk_and_reserve(self):
        result = self.calculate_risk(
            remaining_volume=Decimal("0"),
        )
        self.assertEqual(result.price_risk, Decimal("0"))
        self.assertEqual(result.locked_profit, Decimal("0"))
        self.assertEqual(result.estimated_exit_cost_reserve, Decimal("0"))
        self.assertEqual(result.total_risk, Decimal("0"))

    def test_remaining_risk_uses_conversion_rate(self):
        result = self.calculate_risk(
            quote_to_account_rate=Decimal("0.92"),
        )
        self.assertEqual(result.price_risk, Decimal("92.0000"))
        self.assertEqual(
            result.estimated_exit_cost_reserve,
            Decimal("0.20"),
        )

    def test_rejects_invalid_side(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(side="BUY")

    def test_rejects_float_volume(self):
        with self.assertRaises(TypeError):
            self.calculate_pnl(volume=0.10)

    def test_rejects_non_finite_entry_price(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(entry_price=Decimal("NaN"))

    def test_rejects_zero_entry_price(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(entry_price=Decimal("0"))

    def test_rejects_negative_remaining_volume(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_risk(remaining_volume=Decimal("-0.01"))

    def test_rejects_negative_exit_cost(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_risk(
                estimated_exit_cost_per_lot=Decimal("-1"),
            )

    def test_rejects_zero_conversion_rate(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_risk(
                quote_to_account_rate=Decimal("0"),
            )

    def test_rejects_numeric_value_outside_supported_range(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(
                contract_size=Decimal("1000000000000"),
            )

    def test_rejects_input_that_requires_more_than_eight_decimal_places(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(
                volume=Decimal("0.123456789"),
            )

    def test_accepts_input_with_representable_trailing_zeros(self):
        result = self.calculate_pnl(
            volume=Decimal("0.100000000"),
        )
        self.assertEqual(result, Decimal("100.000000000"))

    def test_rejects_realized_pnl_that_requires_more_than_eight_places(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_pnl(
                execution_price=Decimal("2650.00000001"),
                volume=Decimal("0.10"),
                contract_size=Decimal("1"),
            )

    def test_rejects_remaining_risk_that_requires_more_than_eight_places(self):
        with self.assertRaises(PositionCalculationError):
            self.calculate_risk(
                entry_price=Decimal("2650"),
                current_stop_loss=Decimal("2649.99999999"),
                remaining_volume=Decimal("0.10"),
                contract_size=Decimal("1"),
                estimated_exit_cost_per_lot=Decimal("0"),
            )

    def test_breakeven_stop_price_buy_rounds_up_with_buffer(self):
        # Commission $7/lot * 1.20 = $8.40 / 100 oz = 0.084 -> rounds UP to 0.09
        stop = calculate_breakeven_stop_price(
            side="buy",
            fill_price=Decimal("3780.00"),
            commission_per_lot=Decimal("7"),
            contract_size=Decimal("100"),
            quote_to_account_rate=Decimal("1"),
            tick_size=Decimal("0.01"),
        )
        self.assertEqual(stop, Decimal("3780.09"))

    def test_breakeven_stop_price_sell_rounds_down_with_buffer(self):
        # Commission $7/lot * 1.20 = $8.40 / 100 oz = 0.084 -> rounds DOWN to 3779.91
        stop = calculate_breakeven_stop_price(
            side="sell",
            fill_price=Decimal("3780.00"),
            commission_per_lot=Decimal("7"),
            contract_size=Decimal("100"),
            quote_to_account_rate=Decimal("1"),
            tick_size=Decimal("0.01"),
        )
        self.assertEqual(stop, Decimal("3779.91"))

    def test_monotonic_stop_allows_buy_crossing_entry_into_profit(self):
        validate_monotonic_stop_move(
            side="buy",
            original_stop_loss=Decimal("3760.00"),
            current_stop_loss=Decimal("3780.09"),
            new_stop_loss=Decimal("3795.00"),
        )

    def test_monotonic_stop_rejects_buy_widening_or_noop(self):
        with self.assertRaises(PositionCalculationError):
            validate_monotonic_stop_move(
                side="buy",
                original_stop_loss=Decimal("3760.00"),
                current_stop_loss=Decimal("3780.09"),
                new_stop_loss=Decimal("3780.00"),
            )
        with self.assertRaises(PositionCalculationError):
            validate_monotonic_stop_move(
                side="buy",
                original_stop_loss=Decimal("3760.00"),
                current_stop_loss=Decimal("3780.09"),
                new_stop_loss=Decimal("3780.09"),
            )

    def test_monotonic_stop_allows_sell_crossing_entry_into_profit_and_rejects_widening(self):
        validate_monotonic_stop_move(
            side="sell",
            original_stop_loss=Decimal("3800.00"),
            current_stop_loss=Decimal("3779.91"),
            new_stop_loss=Decimal("3765.00"),
        )
        with self.assertRaises(PositionCalculationError):
            validate_monotonic_stop_move(
                side="sell",
                original_stop_loss=Decimal("3800.00"),
                current_stop_loss=Decimal("3779.91"),
                new_stop_loss=Decimal("3780.00"),
            )


if __name__ == "__main__":
    unittest.main()
