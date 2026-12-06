"""Registry for the frozen 4-strategy S2 default library.

VALIDATION STATUS (Phase 4 — Protocol v1.2.1):
  NO VALIDATED DEFAULT STRATEGY EXISTS IN THIS LIBRARY (0 of 4).
  - s2_a_trend_pullback    : UNVALIDATED / DIAGNOSTIC ONLY (INCONCLUSIVE; negative Training expectancy)
  - s2_b_pullback_window   : UNVALIDATED / NO EDGE FOUND (Training kill rule triggered)
  - s2_c_session_breakout  : UNVALIDATED / NO EDGE FOUND (Training kill rule triggered)
  - s2_d_range_reversion   : UNVALIDATED / NOT TESTABLE (excluded; 0 trials)

The frozen JSON files in this directory remain byte-identical strictly to preserve
SHA-256 manifest reproducibility (MANIFEST_v1.1.1 / v1.2 / v1.2.1).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from research.strategy_s2.schema_validator import validate_strategy_definition

LIBRARY_DIR = Path(__file__).resolve().parent

ALLOWLISTED_LIBRARY_IDS: tuple[str, ...] = (
    "s2_a_trend_pullback",
    "s2_b_pullback_window",
    "s2_c_session_breakout",
    "s2_d_range_reversion",
)

# Phase 4 verdict: NO validated default strategy exists in the S2 library.
HAS_VALIDATED_DEFAULT_STRATEGY: bool = False
VALIDATED_LIBRARY_IDS: tuple[str, ...] = ()

LIBRARY_VALIDATION_STATUS: dict[str, str] = {
    "s2_a_trend_pullback": "UNVALIDATED / NO EDGE FOUND (DIAGNOSTIC ONLY — INCONCLUSIVE)",
    "s2_b_pullback_window": "UNVALIDATED / NO EDGE FOUND",
    "s2_c_session_breakout": "UNVALIDATED / NO EDGE FOUND",
    "s2_d_range_reversion": "UNVALIDATED / NOT TESTABLE",
}

# Condition D5: S2-D marked NOT TESTABLE on available data (12 spaced pooled signals, MDE >= 0.8R).
# Excluded from active default library & selector; retained as research-only.
# Phase 4 note: All entries below are UNVALIDATED / NO EDGE FOUND (retained for harness tests only).
ACTIVE_LIBRARY_IDS: tuple[str, ...] = (
    "s2_a_trend_pullback",
    "s2_b_pullback_window",
    "s2_c_session_breakout",
)
RESEARCH_ONLY_IDS: tuple[str, ...] = ("s2_d_range_reversion",)


def get_strategy_validation_status(strategy_id: str) -> str:
    if strategy_id not in LIBRARY_VALIDATION_STATUS:
        raise KeyError(f"Strategy '{strategy_id}' is not in the frozen S2 allowlist")
    return LIBRARY_VALIDATION_STATUS[strategy_id]


def load_library_strategy(strategy_id: str) -> dict[str, Any]:
    if strategy_id not in ALLOWLISTED_LIBRARY_IDS:
        raise KeyError(f"Strategy '{strategy_id}' is not in the frozen S2 allowlist")
    path = LIBRARY_DIR / f"{strategy_id}.json"
    defn = json.loads(path.read_text(encoding="utf-8"))
    res = validate_strategy_definition(defn)
    if not res.valid:
        raise ValueError(f"Library config {strategy_id} failed validation: {res.errors}")
    return defn


def load_all_library_strategies() -> dict[str, dict[str, Any]]:
    return {sid: load_library_strategy(sid) for sid in ALLOWLISTED_LIBRARY_IDS}
