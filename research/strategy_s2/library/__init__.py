"""Registry for the frozen 4-strategy S2 default library."""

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

# Condition D5: S2-D marked NOT TESTABLE on available data (12 spaced pooled signals, MDE >= 0.8R).
# Excluded from active default library & selector; retained as research-only.
ACTIVE_LIBRARY_IDS: tuple[str, ...] = (
    "s2_a_trend_pullback",
    "s2_b_pullback_window",
    "s2_c_session_breakout",
)
RESEARCH_ONLY_IDS: tuple[str, ...] = ("s2_d_range_reversion",)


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
