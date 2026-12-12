import unittest
from dataclasses import replace
from decimal import Decimal

from app.domains.risk.services.position_sizer import (
    InstrumentSpecification,
    TradeSide,
    calculate_position_size,
)
from app.domains.risk.services.risk_policy import (
    RiskAssessment,
    RiskDecision,
    RiskPolicy,
    RiskPolicyError,
    assess_trade_risk,
)


class RiskPolicyTests(unittest.TestCase):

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

        self.position = calculate_position_size(
            specification=self.specification,
            side=TradeSide.BUY,
            account_currency="USD",
            equity=Decimal("10000"),
            risk_fraction=Decimal("0.01"),
            entry_price=Decimal("2650"),
            stop_loss=Decimal("2640"),
            quote_to_account_rate=Decimal("1"),
            estimated_entry_cost_per_lot=Decimal("0"),
        )

        self.policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.01")
        )

    def assess(self, position=None, policy=None):
        return assess_trade_risk(
            position_size=position or self.position,
            policy=policy or self.policy,
        )

    def test_approves_risk_within_percentage_limit(self):
        result = self.assess()

        self.assertEqual(result.decision, RiskDecision.APPROVED)
        self.assertEqual(result.maximum_allowed_risk, Decimal("100.00"))
        self.assertEqual(result.estimated_trade_risk, Decimal("100.00"))

    def test_approves_risk_below_percentage_limit(self):
        position = replace(
            self.position,
            estimated_total_risk=Decimal("80"),
        )

        result = self.assess(position=position)

        self.assertEqual(result.decision, RiskDecision.APPROVED)

    def test_rejects_risk_above_percentage_limit(self):
        position = replace(
            self.position,
            estimated_total_risk=Decimal("100.01"),
        )

        result = self.assess(position=position)

        self.assertEqual(result.decision, RiskDecision.REJECTED)
        self.assertEqual(result.maximum_allowed_risk, Decimal("100.00"))

    def test_fixed_amount_limit_is_enforced(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.02"),
            max_trade_risk_amount=Decimal("75"),
        )

        position = replace(
            self.position,
            estimated_total_risk=Decimal("80"),
        )

        result = self.assess(position=position, policy=policy)

        self.assertEqual(result.decision, RiskDecision.REJECTED)
        self.assertEqual(result.maximum_allowed_risk, Decimal("75"))

    def test_stricter_percentage_limit_wins(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.005"),
            max_trade_risk_amount=Decimal("100"),
        )

        result = self.assess(policy=policy)

        self.assertEqual(result.decision, RiskDecision.REJECTED)
        self.assertEqual(result.maximum_allowed_risk, Decimal("50.000"))

    def test_stricter_fixed_amount_limit_wins(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.02"),
            max_trade_risk_amount=Decimal("75"),
        )

        result = self.assess(policy=policy)

        self.assertEqual(result.decision, RiskDecision.REJECTED)
        self.assertEqual(result.maximum_allowed_risk, Decimal("75"))

    def test_accepts_exact_fixed_amount_boundary(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.02"),
            max_trade_risk_amount=Decimal("100"),
        )

        result = self.assess(policy=policy)

        self.assertEqual(result.decision, RiskDecision.APPROVED)

    def test_returns_account_currency_and_equity(self):
        result = self.assess()

        self.assertEqual(result.account_currency, "USD")
        self.assertEqual(result.equity, Decimal("10000"))

    def test_rejects_invalid_position_result(self):
        with self.assertRaises(RiskPolicyError):
            assess_trade_risk(
                position_size=None,
                policy=self.policy,
            )

    def test_rejects_invalid_policy(self):
        with self.assertRaises(RiskPolicyError):
            assess_trade_risk(
                position_size=self.position,
                policy=None,
            )

    def test_rejects_float_risk_fraction(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=0.01,
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(policy=policy)

    def test_rejects_risk_fraction_above_one(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("1.01"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(policy=policy)

    def test_rejects_zero_risk_fraction(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(policy=policy)

    def test_rejects_negative_fixed_amount(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.01"),
            max_trade_risk_amount=Decimal("-10"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(policy=policy)

    def test_rejects_float_fixed_amount(self):
        policy = RiskPolicy(
            max_trade_risk_fraction=Decimal("0.01"),
            max_trade_risk_amount=100.0,
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(policy=policy)

    def test_rejects_non_finite_equity(self):
        position = replace(
            self.position,
            equity=Decimal("NaN"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(position=position)

    def test_rejects_non_positive_equity(self):
        position = replace(
            self.position,
            equity=Decimal("0"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(position=position)

    def test_rejects_non_finite_estimated_risk(self):
        position = replace(
            self.position,
            estimated_total_risk=Decimal("Infinity"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(position=position)

    def test_rejects_zero_estimated_risk(self):
        position = replace(
            self.position,
            estimated_total_risk=Decimal("0"),
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(position=position)

    def test_rejects_invalid_account_currency(self):
        position = replace(
            self.position,
            account_currency="usd",
        )

        with self.assertRaises(RiskPolicyError):
            self.assess(position=position)


if __name__ == "__main__":
    unittest.main()
