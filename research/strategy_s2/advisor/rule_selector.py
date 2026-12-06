"""v1 Deterministic explainable rule-based strategy selector (used in backtest & walk-forward).

WARNING (Phase 4 — Protocol v1.2.1): All S2 default library strategies are currently
UNVALIDATED / NO EDGE FOUND. Selector outputs are for research/testing only and MUST NOT
be presented as validated trading strategies.
"""

from __future__ import annotations

from decimal import Decimal

from research.strategy_s2.types import AdvisorOutput, RegimeSnapshot


def select_strategy_rule_based(snapshot: RegimeSnapshot) -> AdvisorOutput:
    """Map causal RegimeSnapshot -> allowlisted strategy_id or NO_RECOMMENDATION."""
    flags: list[str] = []
    if snapshot.session_utc == "ROLLOVER":
        flags.append("ROLLOVER_WINDOW")
        return AdvisorOutput(
            strategy_id="NO_RECOMMENDATION",
            rationale="Rollover window (22:00-01:00 UTC): abstaining from new strategy selection.",
            confidence=Decimal("1.0"),
            evidence_refs=("session_utc=ROLLOVER",),
            risk_flags=tuple(flags),
        )

    if snapshot.scheduled_news_window:
        flags.append("HIGH_IMPACT_NEWS")
        return AdvisorOutput(
            strategy_id="NO_RECOMMENDATION",
            rationale="Scheduled high-impact macro news window active; abstaining.",
            confidence=Decimal("1.0"),
            evidence_refs=("scheduled_news_window=true",),
            risk_flags=tuple(flags),
        )

    if snapshot.spread_state in ("ELEVATED", "ROLLOVER_WIDE", "UNAVAILABLE"):
        flags.append("ELEVATED_SPREAD")
        return AdvisorOutput(
            strategy_id="NO_RECOMMENDATION",
            rationale=f"Spread state is {snapshot.spread_state}; abstaining.",
            confidence=Decimal("1.0"),
            evidence_refs=(f"spread_state={snapshot.spread_state}",),
            risk_flags=tuple(flags),
        )

    st = snapshot.regime_state
    sess = snapshot.session_utc

    if st in ("TREND_UP", "TREND_DOWN") and sess in ("LONDON", "OVERLAP"):
        if snapshot.atr_percentile_100 >= Decimal("55"):
            return AdvisorOutput(
                strategy_id="s2_b_pullback_window",
                rationale=(
                    f"[UNVALIDATED / NO EDGE FOUND] {st} in {sess} with elevated ATR pctile "
                    f"({snapshot.atr_percentile_100:.1f}) and ADX {snapshot.adx_14:.1f}; "
                    "mapping to S2-B pullback-window (research only)."
                ),
                confidence=Decimal("0.70"),
                evidence_refs=(f"regime={st}", f"session={sess}", f"atr_pctile={snapshot.atr_percentile_100:.1f}"),
                risk_flags=(),
            )
        return AdvisorOutput(
            strategy_id="s2_a_trend_pullback",
            rationale=(
                f"[UNVALIDATED / NO EDGE FOUND] {st} in {sess} with ADX {snapshot.adx_14:.1f} and efficiency "
                f"{snapshot.trend_efficiency_20:.2f}; mapping to S2-A trend-pullback (research only)."
            ),
            confidence=Decimal("0.75"),
            evidence_refs=(f"regime={st}", f"session={sess}", f"adx={snapshot.adx_14:.1f}"),
            risk_flags=(),
        )

    if st == "VOLATILE_EXPANSION" and sess in ("LONDON", "OVERLAP"):
        return AdvisorOutput(
            strategy_id="s2_c_session_breakout",
            rationale=(
                f"[UNVALIDATED / NO EDGE FOUND] VOLATILE_EXPANSION in {sess} "
                f"(ATR pctile {snapshot.atr_percentile_100:.1f}, ADX {snapshot.adx_14:.1f}); "
                "mapping to S2-C session breakout (research only)."
            ),
            confidence=Decimal("0.70"),
            evidence_refs=(f"regime={st}", f"session={sess}", f"atr_pctile={snapshot.atr_percentile_100:.1f}"),
            risk_flags=(),
        )

    if st == "RANGE" and sess in ("ASIA", "NY_LATE"):
        # Condition D5: s2_d_range_reversion is marked NOT TESTABLE and excluded from selector.
        return AdvisorOutput(
            strategy_id="NO_RECOMMENDATION",
            rationale=(
                f"RANGE regime in {sess} (ADX {snapshot.adx_14:.1f} < 20): "
                "S2-D range strategy is excluded (NOT TESTABLE on current dataset); abstaining."
            ),
            confidence=Decimal("1.0"),
            evidence_refs=(f"regime={st}", f"session={sess}", "s2_d=NOT_TESTABLE"),
            risk_flags=("MIXED_REGIME",),
        )

    return AdvisorOutput(
        strategy_id="NO_RECOMMENDATION",
        rationale=f"No eligible strategy for regime={st} during session={sess}.",
        confidence=Decimal("0.50"),
        evidence_refs=(f"regime={st}", f"session={sess}"),
        risk_flags=("MIXED_REGIME",),
    )
