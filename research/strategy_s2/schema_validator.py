"""StrategyDefinition v1.1 validator with plain-language errors, abuse limits, and SHA-256."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any

MAX_PAYLOAD_BYTES = 32 * 1024  # 32 KB (Amendment A7)
MAX_NESTING_DEPTH = 6          # Amendment A7
MAX_INDICATORS = 10
MAX_CONDITIONS_PER_SIDE = 8

ALLOWED_INDICATORS = frozenset({"EMA", "SMA", "ATR", "ADX", "RSI", "DONCHIAN", "BOLLINGER", "EMA_SLOPE"})
ALLOWED_OPS = frozenset(
    {"cross_above", "cross_below", "gt", "gte", "lt", "lte", "between", "pullback_n_candles"}
)
ALLOWED_REGIMES = frozenset({"TREND_UP", "TREND_DOWN", "RANGE", "VOLATILE_EXPANSION"})
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,47}$")
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    errors: tuple[str, ...]
    config_sha256: str | None


def _max_depth(obj: Any, current: int = 0) -> int:
    if current > MAX_NESTING_DEPTH + 2:
        return current
    if isinstance(obj, dict):
        if not obj:
            return current + 1
        return max(_max_depth(v, current + 1) for v in obj.values())
    if isinstance(obj, list):
        if not obj:
            return current + 1
        return max(_max_depth(v, current + 1) for v in obj)
    return current


def _has_non_finite_number(obj: Any) -> bool:
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return True
    if isinstance(obj, dict):
        return any(_has_non_finite_number(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_non_finite_number(v) for v in obj)
    return False


def canonical_config_sha256(defn: dict[str, Any]) -> str:
    canonical = json.dumps(defn, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def validate_strategy_json_text(raw_text: str) -> ValidationResult:
    """Validate raw JSON text (enforcing payload size, strict JSON, nesting, and schema)."""
    raw_bytes = raw_text.encode("utf-8")
    if len(raw_bytes) > MAX_PAYLOAD_BYTES:
        return ValidationResult(
            False,
            (f"Payload exceeds maximum allowed size of {MAX_PAYLOAD_BYTES} bytes (got {len(raw_bytes)}).",),
            None,
        )

    def _reject_nan(val: str) -> Any:
        raise ValueError(f"Non-finite numeric literal '{val}' is not allowed.")

    try:
        parsed = json.loads(raw_text, parse_constant=_reject_nan)
    except Exception as exc:
        return ValidationResult(False, (f"Invalid JSON: {exc}",), None)

    return validate_strategy_definition(parsed)


def validate_strategy_definition(defn: Any) -> ValidationResult:
    """Validate a parsed StrategyDefinition v1.1 dict with plain-language error messages."""
    errors: list[str] = []

    if not isinstance(defn, dict):
        return ValidationResult(False, ("Strategy definition must be a JSON object.",), None)

    if _max_depth(defn) > MAX_NESTING_DEPTH:
        return ValidationResult(
            False,
            (f"JSON nesting depth exceeds maximum allowed depth of {MAX_NESTING_DEPTH}.",),
            None,
        )

    if _has_non_finite_number(defn):
        return ValidationResult(False, ("Non-finite numbers (NaN or Infinity) are forbidden.",), None)

    required_top = {
        "schema_version", "strategy_id", "name", "version", "mode", "instrument",
        "timeframe", "indicators", "entry", "stop_loss", "exits", "session_filter", "news_filter",
    }
    allowed_top = required_top | {"higher_timeframe_bias", "regime_eligibility"}

    for key in sorted(required_top - set(defn.keys())):
        errors.append(f"Missing required field '{key}'.")
    for key in sorted(set(defn.keys()) - allowed_top):
        errors.append(f"Unknown top-level field '{key}' is not permitted.")

    if defn.get("schema_version") != "1.1.0":
        errors.append("schema_version must be exactly '1.1.0'.")
    if not isinstance(defn.get("strategy_id"), str) or not ID_RE.fullmatch(defn["strategy_id"]):
        errors.append("strategy_id must be 3-48 lowercase alphanumeric characters, underscores, or hyphens.")
    if not isinstance(defn.get("version"), str) or not SEMVER_RE.fullmatch(defn["version"]):
        errors.append("version must follow semantic versioning (e.g. '1.0.0').")
    if defn.get("mode") not in ("mode_1_user", "mode_2_library"):
        errors.append("mode must be 'mode_1_user' or 'mode_2_library'.")
    if defn.get("instrument") != "XAUUSD":
        errors.append("instrument must be 'XAUUSD'.")
    if defn.get("timeframe") != "M5":
        errors.append("timeframe must be 'M5'.")

    # Indicators
    aliases: set[str] = set()
    indicators = defn.get("indicators")
    if not isinstance(indicators, list) or not (1 <= len(indicators) <= MAX_INDICATORS):
        errors.append(f"indicators must be a list of 1 to {MAX_INDICATORS} allowlisted indicators.")
    else:
        for idx, ind in enumerate(indicators):
            if not isinstance(ind, dict):
                errors.append(f"indicators[{idx}] must be an object.")
                continue
            alias = ind.get("alias")
            itype = ind.get("type")
            params = ind.get("params")
            if not isinstance(alias, str) or not ALIAS_RE.fullmatch(alias):
                errors.append(f"indicators[{idx}].alias must match ^[a-z][a-z0-9_]{{1,31}}$.")
            elif alias in aliases:
                errors.append(f"Duplicate indicator alias '{alias}'.")
            else:
                aliases.add(alias)
            if itype not in ALLOWED_INDICATORS:
                errors.append(f"indicators[{idx}].type '{itype}' is not in the allowlist.")
            if not isinstance(params, dict):
                errors.append(f"indicators[{idx}].params must be an object.")
            else:
                period = params.get("period")
                if not isinstance(period, int) or isinstance(period, bool) or not (2 <= period <= 200):
                    errors.append(f"indicators[{idx}].params.period must be an integer between 2 and 200.")

    # Entry
    entry = defn.get("entry")
    if not isinstance(entry, dict):
        errors.append("entry must be an object.")
    else:
        if entry.get("execution_timing") != "next_candle_open":
            errors.append("entry.execution_timing must be 'next_candle_open' (look-ahead prevention).")
        eval_model = entry.get("evaluation_model")
        if eval_model == "condition_rules":
            for side_key in ("long_conditions", "short_conditions"):
                conds = entry.get(side_key)
                if not isinstance(conds, list) or not (1 <= len(conds) <= MAX_CONDITIONS_PER_SIDE):
                    errors.append(f"entry.{side_key} must contain 1 to {MAX_CONDITIONS_PER_SIDE} rules.")
                else:
                    for cidx, cond in enumerate(conds):
                        if not isinstance(cond, dict) or cond.get("op") not in ALLOWED_OPS:
                            errors.append(f"entry.{side_key}[{cidx}].op is invalid or missing.")
                            continue
                        for op_side in ("left", "right"):
                            operand = cond.get(op_side)
                            if isinstance(operand, dict) and operand.get("kind") == "indicator":
                                ref = operand.get("alias")
                                if ref not in aliases:
                                    errors.append(
                                        f"entry.{side_key}[{cidx}].{op_side} references undefined indicator '{ref}'."
                                    )
        elif eval_model == "pullback_window_state_machine":
            sm = entry.get("state_machine")
            if not isinstance(sm, dict):
                errors.append("entry.state_machine is required for pullback_window_state_machine.")
            else:
                if sm.get("fast_ema_alias") not in aliases:
                    errors.append("entry.state_machine.fast_ema_alias must reference a defined indicator.")
                if sm.get("atr_alias") not in aliases:
                    errors.append("entry.state_machine.atr_alias must reference a defined indicator.")
                basket = sm.get("basket_ema_aliases", [])
                if not isinstance(basket, list) or not (2 <= len(basket) <= 4):
                    errors.append("entry.state_machine.basket_ema_aliases must list 2 to 4 aliases.")
                elif any(a not in aliases for a in basket):
                    errors.append("entry.state_machine.basket_ema_aliases contains undefined indicator alias.")
        else:
            errors.append("entry.evaluation_model must be 'condition_rules' or 'pullback_window_state_machine'.")

    # Mandatory stop-loss
    sl = defn.get("stop_loss")
    if not isinstance(sl, dict):
        errors.append("stop_loss is mandatory and must be an object.")
    else:
        min_pts = sl.get("min_stop_points")
        max_pts = sl.get("max_stop_points")
        if not isinstance(min_pts, (int, float)) or isinstance(min_pts, bool) or not (30 <= min_pts <= 1000):
            errors.append("stop_loss.min_stop_points must be between 30 and 1000.")
        if not isinstance(max_pts, (int, float)) or isinstance(max_pts, bool) or not (100 <= max_pts <= 5000):
            errors.append("stop_loss.max_stop_points must be between 100 and 5000.")
        if isinstance(min_pts, (int, float)) and isinstance(max_pts, (int, float)) and min_pts >= max_pts:
            errors.append("stop_loss.min_stop_points must be strictly less than max_stop_points.")
        rtype = sl.get("rule_type")
        if rtype == "atr_multiple":
            if sl.get("atr_alias") not in aliases:
                errors.append("stop_loss.atr_alias must reference a defined ATR indicator.")
            mult = sl.get("atr_multiplier")
            if not isinstance(mult, (int, float)) or isinstance(mult, bool) or not (0.5 <= mult <= 4.0):
                errors.append("stop_loss.atr_multiplier must be between 0.5 and 4.0.")
        elif rtype == "swing_structure":
            lb = sl.get("structure_lookback_bars")
            if not isinstance(lb, int) or isinstance(lb, bool) or not (3 <= lb <= 30):
                errors.append("stop_loss.structure_lookback_bars must be an integer between 3 and 30.")
        else:
            errors.append("stop_loss.rule_type must be 'atr_multiple' or 'swing_structure'.")

    # Exits
    exits = defn.get("exits")
    if not isinstance(exits, dict):
        errors.append("exits must be an object.")
    else:
        if exits.get("close_on_calendar_boundary") is not True:
            errors.append("exits.close_on_calendar_boundary must be true (Amendment A3).")
        tp = exits.get("take_profit_r")
        if tp is not None and (not isinstance(tp, (int, float)) or isinstance(tp, bool) or not (0.8 <= tp <= 6.0)):
            errors.append("exits.take_profit_r must be null or between 0.8 and 6.0.")

    # Session filter
    sf = defn.get("session_filter")
    if not isinstance(sf, dict) or not isinstance(sf.get("allowed_utc_windows"), list) or not sf["allowed_utc_windows"]:
        errors.append("session_filter.allowed_utc_windows must contain 1 to 3 UTC windows.")
    else:
        for widx, win in enumerate(sf["allowed_utc_windows"]):
            if not isinstance(win, dict) or not TIME_RE.fullmatch(str(win.get("start_utc", ""))) or not TIME_RE.fullmatch(str(win.get("end_utc", ""))):
                errors.append(f"session_filter.allowed_utc_windows[{widx}] must have valid HH:MM UTC times.")

    if errors:
        return ValidationResult(False, tuple(errors), None)

    return ValidationResult(True, (), canonical_config_sha256(defn))
