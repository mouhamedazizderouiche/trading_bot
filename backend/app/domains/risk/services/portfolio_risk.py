from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import Enum
import re
from typing import Sequence


_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$", re.ASCII)


class PortfolioRiskError(ValueError):
    """Raised when aggregate risk inputs are invalid."""


class PortfolioRiskDecision(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class OpenPositionRisk:
    """Verified stop-loss risk for one existing open position."""

    position_id: str
    account_currency: str
    risk_amount: Decimal


@dataclass(frozen=True, slots=True)
class AggregateRiskPolicy:
    """Maximum permitted risk across all open positions and a new trade."""

    account_currency: str
    max_open_risk_fraction: Decimal
    max_open_risk_amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class AggregateRiskAssessment:
    decision: PortfolioRiskDecision
    account_currency: str
    equity: Decimal
    current_open_risk: Decimal
    proposed_trade_risk: Decimal
    projected_total_risk: Decimal
    maximum_allowed_risk: Decimal
    remaining_risk_capacity: Decimal
    reason: str


def _require_decimal(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal):
        raise PortfolioRiskError(f"{name} must be a Decimal")

    if not value.is_finite():
        raise PortfolioRiskError(f"{name} must be finite")


def _validate_currency(name: str, value: str) -> None:
    if (
        not isinstance(value, str)
        or not _CURRENCY_PATTERN.fullmatch(value)
    ):
        raise PortfolioRiskError(f"{name} must be a valid uppercase currency")


def assess_portfolio_risk(
    *,
    equity: Decimal,
    existing_positions: Sequence[OpenPositionRisk],
    proposed_trade_risk: Decimal,
    policy: AggregateRiskPolicy,
) -> AggregateRiskAssessment:
    """
    Assess projected account risk without accessing a database or executing trades.

    Every existing position must provide a verified estimated risk amount in the
    account currency. Zero calculated risk (for example, a breakeven or
    profit-locked stop) is accepted by the portfolio check, but never means the
    position is "safe" — gaps, slippage, execution failures, and unverified
    broker-side SL remain possible and must be tracked separately.
    """

    if not isinstance(policy, AggregateRiskPolicy):
        raise PortfolioRiskError("Invalid aggregate risk policy")

    _validate_currency("policy account_currency", policy.account_currency)

    _require_decimal("equity", equity)
    _require_decimal("max_open_risk_fraction", policy.max_open_risk_fraction)
    _require_decimal("proposed_trade_risk", proposed_trade_risk)

    if equity <= Decimal("0"):
        raise PortfolioRiskError("Equity must be greater than zero")

    if not (
        Decimal("0")
        < policy.max_open_risk_fraction
        <= Decimal("1")
    ):
        raise PortfolioRiskError(
            "max_open_risk_fraction must be greater than 0 and at most 1"
        )

    if proposed_trade_risk <= Decimal("0"):
        raise PortfolioRiskError(
            "Proposed trade risk must be greater than zero"
        )

    if policy.max_open_risk_amount is not None:
        _require_decimal(
            "max_open_risk_amount",
            policy.max_open_risk_amount,
        )
        if policy.max_open_risk_amount <= Decimal("0"):
            raise PortfolioRiskError(
                "max_open_risk_amount must be greater than zero"
            )

    if not isinstance(existing_positions, (list, tuple)):
        raise PortfolioRiskError(
            "existing_positions must be a list or tuple"
        )

    with localcontext() as context:
        context.prec = 50

        seen_ids: set[str] = set()
        current_open_risk = Decimal("0")

        for position in existing_positions:
            if not isinstance(position, OpenPositionRisk):
                raise PortfolioRiskError(
                    "Invalid existing position risk record"
                )

            if (
                not isinstance(position.position_id, str)
                or not position.position_id.strip()
                or position.position_id != position.position_id.strip()
            ):
                raise PortfolioRiskError("Invalid position ID")

            if position.position_id in seen_ids:
                raise PortfolioRiskError("Duplicate open position ID")

            seen_ids.add(position.position_id)

            _validate_currency(
                "position account_currency",
                position.account_currency,
            )

            if position.account_currency != policy.account_currency:
                raise PortfolioRiskError(
                    "Position currency does not match policy account currency"
                )

            _require_decimal("position risk_amount", position.risk_amount)

            if position.risk_amount < Decimal("0"):
                raise PortfolioRiskError(
                    "Existing position risk cannot be negative"
                )

            current_open_risk += position.risk_amount

        percentage_limit = equity * policy.max_open_risk_fraction

        limits = [percentage_limit]

        if policy.max_open_risk_amount is not None:
            limits.append(policy.max_open_risk_amount)

        maximum_allowed_risk = min(limits)
        projected_total_risk = current_open_risk + proposed_trade_risk
        remaining_capacity = max(
            Decimal("0"),
            maximum_allowed_risk - current_open_risk,
        )

    approved = projected_total_risk <= maximum_allowed_risk

    if approved:
        decision = PortfolioRiskDecision.APPROVED
        reason = "Projected account risk is within configured limits."
    else:
        decision = PortfolioRiskDecision.REJECTED
        reason = "Projected account risk exceeds the configured limit."

    return AggregateRiskAssessment(
        decision=decision,
        account_currency=policy.account_currency,
        equity=equity,
        current_open_risk=current_open_risk,
        proposed_trade_risk=proposed_trade_risk,
        projected_total_risk=projected_total_risk,
        maximum_allowed_risk=maximum_allowed_risk,
        remaining_risk_capacity=remaining_capacity,
        reason=reason,
    )
