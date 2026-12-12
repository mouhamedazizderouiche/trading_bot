import unittest
from decimal import Decimal

from app.domains.risk.services.position_sizer import (
    InstrumentSpecification,
    RiskCalculationError,
    TradeSide,
    calculate_position_size,
)


class PositionSizerTests(unittest.TestCase):

    def setUp(self):
        self.specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("100"),
            volume_step=Decimal("0.01"),
        )

    def calculate(self, **overrides):
        arguments = {
            "specification": self.specification,
            "side": TradeSide.BUY,
            "account_currency": "USD",
            "equity": Decimal("10000"),
            "risk_fraction": Decimal("0.01"),
            "entry_price": Decimal("2650"),
            "stop_loss": Decimal("2640"),
            "quote_to_account_rate": Decimal("1"),
            "estimated_entry_cost_per_lot": Decimal("0"),
        }
        arguments.update(overrides)
        return calculate_position_size(**arguments)

    def test_calculates_expected_xauusd_position_size(self):
        result = self.calculate()
        self.assertEqual(result.risk_budget, Decimal("100.00"))
        self.assertEqual(result.price_risk_per_lot, Decimal("1000"))
        self.assertEqual(result.raw_volume, Decimal("0.1"))
        self.assertEqual(result.volume, Decimal("0.10"))
        self.assertEqual(result.estimated_total_risk, Decimal("100.00"))

    def test_includes_estimated_entry_costs_excluding_spread(self):
        result = self.calculate(
            estimated_entry_cost_per_lot=Decimal("20")
        )
        self.assertEqual(result.estimated_entry_cost_per_lot, Decimal("20"))
        self.assertEqual(result.total_risk_per_lot, Decimal("1020"))
        self.assertEqual(result.volume, Decimal("0.09"))
        self.assertLessEqual(result.estimated_total_risk, result.risk_budget)

    def test_converts_quote_currency_to_account_currency(self):
        result = self.calculate(
            account_currency="EUR",
            quote_to_account_rate=Decimal("0.92"),
        )
        self.assertEqual(result.price_risk_per_lot, Decimal("920"))
        self.assertEqual(result.volume, Decimal("0.10"))

    def test_calculates_sell_position(self):
        result = self.calculate(
            side=TradeSide.SELL,
            entry_price=Decimal("2650"),
            stop_loss=Decimal("2660"),
        )
        self.assertEqual(result.price_distance, Decimal("10"))
        self.assertEqual(result.volume, Decimal("0.10"))

    def test_rounds_volume_down(self):
        result = self.calculate(equity=Decimal("10500"))
        self.assertEqual(result.raw_volume, Decimal("0.105"))
        self.assertEqual(result.volume, Decimal("0.10"))

    def test_caps_volume_at_instrument_maximum(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("0.05"),
            volume_step=Decimal("0.01"),
        )
        result = self.calculate(specification=specification)
        self.assertEqual(result.volume, Decimal("0.05"))
        self.assertLessEqual(result.estimated_total_risk, result.risk_budget)

    def test_floors_unaligned_maximum_to_volume_step(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("0.059"),
            volume_step=Decimal("0.01"),
        )
        result = self.calculate(specification=specification)
        self.assertEqual(result.volume, Decimal("0.05"))

    def test_rejects_volume_below_instrument_minimum(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(equity=Decimal("100"))

    def test_rejects_buy_stop_above_entry(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(stop_loss=Decimal("2660"))

    def test_rejects_buy_stop_equal_to_entry(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(stop_loss=Decimal("2650"))

    def test_rejects_sell_stop_below_entry(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(
                side=TradeSide.SELL,
                stop_loss=Decimal("2640"),
            )

    def test_rejects_float_equity(self):
        with self.assertRaises(TypeError):
            self.calculate(equity=10000.0)

    def test_rejects_non_finite_equity(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(equity=Decimal("NaN"))

    def test_rejects_zero_conversion_rate(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(quote_to_account_rate=Decimal("0"))

    def test_rejects_same_currency_conversion_mismatch(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(quote_to_account_rate=Decimal("0.92"))

    def test_accepts_same_currency_conversion_rate_of_one(self):
        result = self.calculate(quote_to_account_rate=Decimal("1"))
        self.assertEqual(result.quote_to_account_rate, Decimal("1"))

    def test_rejects_negative_costs(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(estimated_entry_cost_per_lot=Decimal("-1"))

    def test_rejects_risk_fraction_above_one(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(risk_fraction=Decimal("1.01"))

    def test_rejects_minimum_volume_not_aligned_to_step(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.015"),
            volume_max=Decimal("100"),
            volume_step=Decimal("0.01"),
        )
        with self.assertRaises(RiskCalculationError):
            self.calculate(specification=specification)

    def test_rejects_invalid_currency(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(account_currency="US")

    def test_rejects_invalid_side(self):
        with self.assertRaises(RiskCalculationError):
            self.calculate(side="BUY")

    def test_rejects_float_contract_size(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=100.0,
            volume_min=Decimal("0.01"),
            volume_max=Decimal("100"),
            volume_step=Decimal("0.01"),
        )
        with self.assertRaises(TypeError):
            self.calculate(specification=specification)

    def test_rejects_non_finite_contract_size(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("Infinity"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("100"),
            volume_step=Decimal("0.01"),
        )
        with self.assertRaises(RiskCalculationError):
            self.calculate(specification=specification)

    def test_rejects_float_volume_step(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("100"),
            volume_step=0.01,
        )
        with self.assertRaises(TypeError):
            self.calculate(specification=specification)

    def test_rejects_non_finite_volume_maximum(self):
        specification = InstrumentSpecification(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            contract_size=Decimal("100"),
            volume_min=Decimal("0.01"),
            volume_max=Decimal("NaN"),
            volume_step=Decimal("0.01"),
        )
        with self.assertRaises(RiskCalculationError):
            self.calculate(specification=specification)


if __name__ == "__main__":
    unittest.main()
