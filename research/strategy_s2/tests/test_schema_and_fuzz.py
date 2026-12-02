"""Schema validation & fuzz/abuse tests (Amendment A7)."""

from __future__ import annotations

import copy
import json

from research.strategy_s2.library import ALLOWLISTED_LIBRARY_IDS, load_all_library_strategies
from research.strategy_s2.schema_validator import (
    MAX_PAYLOAD_BYTES,
    validate_strategy_definition,
    validate_strategy_json_text,
)


def test_all_four_default_library_strategies_validate():
    lib = load_all_library_strategies()
    assert tuple(lib.keys()) == ALLOWLISTED_LIBRARY_IDS
    for sid, defn in lib.items():
        res = validate_strategy_definition(defn)
        assert res.valid, f"{sid} failed: {res.errors}"
        assert res.config_sha256 is not None and len(res.config_sha256) == 64


def test_rejects_oversized_payload():
    oversized = '{"pad": "' + ("a" * (MAX_PAYLOAD_BYTES + 100)) + '"}'
    res = validate_strategy_json_text(oversized)
    assert not res.valid
    assert any("maximum allowed size" in e for e in res.errors)


def test_rejects_deep_nesting():
    nested: dict = {"leaf": 1}
    for _ in range(10):
        nested = {"child": nested}
    res = validate_strategy_definition(nested)
    assert not res.valid
    assert any("nesting depth" in e for e in res.errors)


def test_rejects_nan_and_infinity():
    res_nan = validate_strategy_json_text('{"schema_version": "1.1.0", "x": NaN}')
    assert not res_nan.valid
    res_inf = validate_strategy_json_text('{"schema_version": "1.1.0", "x": Infinity}')
    assert not res_inf.valid
    res_py = validate_strategy_definition({"schema_version": "1.1.0", "bad": float("inf")})
    assert not res_py.valid


def test_rejects_unknown_fields_and_missing_stop_and_bad_bounds():
    base = copy.deepcopy(load_all_library_strategies()["s2_a_trend_pullback"])
    base["evil_code"] = "import os"
    base["stop_loss"]["min_stop_points"] = 2000
    base["stop_loss"]["max_stop_points"] = 500
    base["exits"]["close_on_calendar_boundary"] = False
    res = validate_strategy_definition(base)
    assert not res.valid
    joined = " | ".join(res.errors)
    assert "Unknown top-level field" in joined
    assert "min_stop_points must be strictly less" in joined
    assert "close_on_calendar_boundary" in joined


def test_rejects_undefined_indicator_reference():
    base = copy.deepcopy(load_all_library_strategies()["s2_c_session_breakout"])
    base["entry"]["long_conditions"][0]["right"]["alias"] = "nonexistent_ind"
    res = validate_strategy_definition(base)
    assert not res.valid
    assert any("undefined indicator" in e for e in res.errors)
