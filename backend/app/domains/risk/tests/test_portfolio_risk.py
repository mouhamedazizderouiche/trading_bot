import unittest
from decimal import Decimal

from app.domains.risk.services.portfolio_risk import (
    AggregateRiskPolicy,
    OpenPositionRisk,
    PortfolioRiskDecision,
    PortfolioRiskError,
    assess_portfolio_risk,
)


class PortfolioRiskTests(unittest.TestCase):

    def setUp(self):
        self.policy = AggregateRiskPolicy(
            account_currency="USD",
            max_open_risk_fraction=Decimal("0.02"),
        )

        self.positions = [
            OpenPositionRisk(
                position_id="position-1",
                account_currency="USD",
                risk_amount=Decimal("60"),
            ),
            OpenPositionRisk(
                position_id="position-2",
                account_currency="USD",
                risk_amount=Decimal("50"),
            ),
        ]

    def assess(self, **overrides):
        arguments = {
            "equity": Decimal("10000"),
            "existing_positions": self.positions,
            "proposed_trade_risk": Decimal("10"),
            "policy": self.policy,
        }
        arguments.update(overrides)
        return assess_portfolio_risk(**arguments)

    def test_approves_trade_within_total_risk_limit(self):
        result = self.assess(
            proposed_trade_risk=Decimal("70"),
        )

        self.assertEqual(result.decision, PortfolioRiskDecision.APPROVED)
        self.assertEqual(result.current_open_risk, Decimal("110"))
        self.assertEqual(result.projected_total_risk, Decimal("180"))
        self.assertEqual(result.maximum_allowed_risk, Decimal("200"))

    def test_rejects_trade_exceeding_total_risk_limit(self):
        result = self.assess(
            proposed_trade_risk=Decimal("100"),
        )

        self.assertEqual(result.decision, PortfolioRiskDecision.REJECTED)
        self.assertEqual(result.projected_total_risk, Decimal("210"))

    def test_accepts_exact_total_risk_boundary(self):
        result = self.assess(
            proposed_trade_risk=Decimal("90"),
        )

        self.assertEqual(result.decision, PortfolioRiskDecision.APPROVED)
        self.assertEqual(result.projected_total_risk, Decimal("200"))

    def test_calculates_current_open_risk(self):
        result = self.assess()

        self.assertEqual(result.current_open_risk, Decimal("110"))

    def test_calculates_remaining_capacity(self):
        result = self.assess()

        self.assertEqual(result.remaining_risk_capacity, Decimal("90"))

    def test_remaining_capacity_never_becomes_negative(self):
        positions = [
            OpenPositionRisk("position-1", "USD", Decimal("250"))
        ]

        result = self.assess(
            existing_positions=positions,
            proposed_trade_risk=Decimal("10"),
        )

        self.assertEqual(result.remaining_risk_capacity, Decimal("0"))
        self.assertEqual(result.decision, PortfolioRiskDecision.REJECTED)

    def test_rejects_existing_exposure_already_above_limit(self):
        positions = [
            OpenPositionRisk("position-1", "USD", Decimal("210"))
        ]

        result = self.assess(
            existing_positions=positions,
            proposed_trade_risk=Decimal("1"),
        )

        self.assertEqual(result.decision, PortfolioRiskDecision.REJECTED)

    def test_fixed_amount_limit_is_enforced(self):
        policy = AggregateRiskPolicy(
            account_currency="USD",
            max_open_risk_fraction=Decimal("0.05"),
            max_open_risk_amount=Decimal("150"),
        )

        result = self.assess(
            policy=policy,
            proposed_trade_risk=Decimal("50"),
        )

        self.assertEqual(result.maximum_allowed_risk, Decimal("150"))
        self.assertEqual(result.decision, PortfolioRiskDecision.REJECTED)

    def test_stricter_percentage_limit_wins(self):
        policy = AggregateRiskPolicy(
            account_currency="USD",
            max_open_risk_fraction=Decimal("0.01"),
            max_open_risk_amount=Decimal("500"),
        )

        result = self.assess(policy=policy)

        self.assertEqual(result.maximum_allowed_risk, Decimal("100"))

    def test_stricter_fixed_amount_limit_wins(self):
        policy = AggregateRiskPolicy(
            account_currency="USD",
            max_open_risk_fraction=Decimal("0.05"),
            max_open_risk_amount=Decimal("100"),
        )

        result = self.assess(policy=policy)

        self.assertEqual(result.maximum_allowed_risk, Decimal("100"))

    def test_rejects_currency_mismatch(self):
        positions = [
            OpenPositionRisk("position-1", "EUR", Decimal("60"))
        ]

        with self.assertRaises(PortfolioRiskError):
            self.assess(existing_positions=positions)

    def test_rejects_duplicate_position_ids(self):
        positions = [
            OpenPositionRisk("same-id", "USD", Decimal("60")),
            OpenPositionRisk("same-id", "USD", Decimal("50")),
        ]

        with self.assertRaises(PortfolioRiskError):
            self.assess(existing_positions=positions)

    def test_rejects_invalid_position_record(self):
        with self.assertRaises(PortfolioRiskError):
            self.assess(existing_positions=[None])

    def test_rejects_float_position_risk(self):
        positions = [
            OpenPositionRisk("position-1", "USD", 60.0)
        ]

        with self.assertRaises(PortfolioRiskError):
            self.assess(existing_positions=positions)

    def test_accepts_zero_position_risk_without_raising(self):
        positions = [
            OpenPositionRisk("position-1", "USD", Decimal("0")),
            OpenPositionRisk("position-2", "USD", Decimal("40")),
        ]

        result = self.assess(existing_positions=positions)
        self.assertEqual(result.decision, PortfolioRiskDecision.APPROVED)
        self.assertEqual(result.current_open_risk, Decimal("40"))
        self.assertEqual(result.projected_total_risk, Decimal("50"))

    def test_rejects_negative_position_risk(self):
        positions = [
            OpenPositionRisk("position-1", "USD", Decimal("-1"))
        ]

        with self.assertRaises(PortfolioRiskError):
            self.assess(existing_positions=positions)

    def test_rejects_non_finite_equity(self):
        with self.assertRaises(PortfolioRiskError):
            self.assess(equity=Decimal("NaN"))

    def test_rejects_non_positive_equity(self):
        with self.assertRaises(PortfolioRiskError):
            self.assess(equity=Decimal("0"))

    def test_rejects_non_positive_proposed_risk(self):
        with self.assertRaises(PortfolioRiskError):
            self.assess(proposed_trade_risk=Decimal("0"))

    def test_rejects_invalid_policy_currency(self):
        policy = AggregateRiskPolicy(
            account_currency="usd",
            max_open_risk_fraction=Decimal("0.02"),
        )

        with self.assertRaises(PortfolioRiskError):
            self.assess(policy=policy)

    def test_rejects_invalid_risk_fraction(self):
        policy = AggregateRiskPolicy(
            account_currency="USD",
            max_open_risk_fraction=Decimal("0"),
        )

        with self.assertRaises(PortfolioRiskError):
            self.assess(policy=policy)


if __name__ == "__main__":
    unittest.main()
