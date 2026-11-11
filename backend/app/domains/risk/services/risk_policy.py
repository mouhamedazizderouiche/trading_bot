from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
import re

from app.domains.risk.services.position_sizer import PositionSizeResult


_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$", re.ASCII)


class RiskPolicyError(ValueError):
    """Raised when risk policy inputs or configuration are invalid."""


class RiskDecision(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class RiskPolicy:
    """
    Per-trade risk limits.

    max_trade_risk_amount, when supplied, is denominated
    in the proposed position's account currency.
    """

    max_trade_risk_fraction: Decimal
    max_trade_risk_amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    decision: RiskDecision
    account_currency: str
    equity: Decimal
    estimated_trade_risk: Decimal
    maximum_allowed_risk: Decimal
    reason: str


def _require_decimal(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal):
        raise RiskPolicyError(f"{name} must be a Decimal")

    if not value.is_finite():
        raise RiskPolicyError(f"{name} must be finite")


def _validate_policy(policy: RiskPolicy) -> None:
    if not isinstance(policy, RiskPolicy):
        raise RiskPolicyError("Invalid risk policy")

    _require_decimal(
        "max_trade_risk_fraction",
        policy.max_trade_risk_fraction,
    )

    if not (
        Decimal("0")
        < policy.max_trade_risk_fraction
        <= Decimal("1")
    ):
        raise RiskPolicyError(
            "max_trade_risk_fraction must be greater than 0 and at most 1"
        )

    if policy.max_trade_risk_amount is not None:
        _require_decimal(
            "max_trade_risk_amount",
            policy.max_trade_risk_amount,
        )

        if policy.max_trade_risk_amount <= Decimal("0"):
            raise RiskPolicyError(
                "max_trade_risk_amount must be greater than zero"
            )


def assess_trade_risk(
    *,
    position_size: PositionSizeResult,
    policy: RiskPolicy,
) -> RiskAssessment:
    """
    Independently assess a calculated position against risk limits.

    This function does not execute, reserve, or submit an order.
    A rejection is an explicit decision; malformed input raises
    RiskPolicyError and cannot produce an approval.
    """

    if not isinstance(position_size, PositionSizeResult):
        raise RiskPolicyError("Invalid position size result")

    _validate_policy(policy)

    if (
        not isinstance(position_size.account_currency, str)
        or not _CURRENCY_PATTERN.fullmatch(
            position_size.account_currency
        )
    ):
        raise RiskPolicyError("Invalid account currency")

    _require_decimal("equity", position_size.equity)
    _require_decimal(
        "estimated_total_risk",
        position_size.estimated_total_risk,
    )

    if position_size.equity <= Decimal("0"):
        raise RiskPolicyError("Equity must be greater than zero")

    if position_size.estimated_total_risk <= Decimal("0"):
        raise RiskPolicyError(
            "Estimated trade risk must be greater than zero"
        )

    percentage_limit = (
        position_size.equity * policy.max_trade_risk_fraction
    )

    limits = [percentage_limit]

    if policy.max_trade_risk_amount is not None:
        limits.append(policy.max_trade_risk_amount)

    maximum_allowed_risk = min(limits)

    if position_size.estimated_total_risk > maximum_allowed_risk:
        return RiskAssessment(
            decision=RiskDecision.REJECTED,
            account_currency=position_size.account_currency,
            equity=position_size.equity,
            estimated_trade_risk=position_size.estimated_total_risk,
            maximum_allowed_risk=maximum_allowed_risk,
            reason="Estimated trade risk exceeds the configured limit.",
        )

    return RiskAssessment(
        decision=RiskDecision.APPROVED,
        account_currency=position_size.account_currency,
        equity=position_size.equity,
        estimated_trade_risk=position_size.estimated_total_risk,
        maximum_allowed_risk=maximum_allowed_risk,
        reason="Estimated trade risk is within configured limits.",
    )
