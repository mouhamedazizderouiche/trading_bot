"""Causal strategy signal engine (condition_rules + S2-B 4-phase state machine).

Signals only: emits Signal(side, mandatory proposed_stop_loss, rationale, indicator_snapshot)
on completed M5 candles within each contiguous segment. Resets at every gap/segment boundary.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from research.strategy_s2.data_loader import split_into_segments
from research.strategy_s2.indicators import causal_htf_ema_bias, compute_indicator_map
from research.strategy_s2.schema_validator import validate_strategy_definition
from research.strategy_s2.types import Candle, DEFAULT_XAUUSD_SPEC, Signal, SymbolSpec

HTF_SECONDS = {"M15": 900, "M30": 1800, "H1": 3600, "H4": 14400}


def parse_utc_windows(windows: list[dict[str, str]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for w in windows:
        sh, sm = (int(x) for x in w["start_utc"].split(":"))
        eh, em = (int(x) for x in w["end_utc"].split(":"))
        out.append((sh * 60 + sm, eh * 60 + em))
    return out


def _in_session(candle: Candle, windows: list[tuple[int, int]], exclude_rollover: bool) -> bool:
    m = candle.timestamp_utc.hour * 60 + candle.timestamp_utc.minute
    if exclude_rollover and (m >= 22 * 60 or m < 1 * 60):
        return False
    return any(s <= m < e for s, e in windows)


def _eval_operand(
    operand: dict[str, Any],
    candles: list[Candle],
    ind_map: dict[str, dict[str, list[Decimal | None]]],
    idx: int,
) -> Decimal | None:
    shift = int(operand.get("shift", 0))
    j = idx - shift
    if j < 0:
        return None
    kind = operand["kind"]
    if kind == "constant":
        return Decimal(str(operand["value"]))
    if kind == "price":
        return getattr(candles[j], operand["field"])
    if kind == "indicator":
        sub = operand.get("sub_field", "value")
        return ind_map[operand["alias"]][sub][j]
    return None


def _eval_condition(
    cond: dict[str, Any],
    candles: list[Candle],
    ind_map: dict[str, dict[str, list[Decimal | None]]],
    idx: int,
) -> bool:
    op = cond["op"]
    if op == "pullback_n_candles":
        direction = cond["pullback_direction"]
        min_c = int(cond.get("min_candles", 1))
        max_c = int(cond.get("max_candles", 3))
        touch_alias = cond["touch_indicator_alias"]
        if idx < max_c + 1:
            return False
        touched = 0
        for k in range(1, max_c + 1):
            c = candles[idx - k]
            ind_v = ind_map[touch_alias]["value"][idx - k]
            if ind_v is None:
                return False
            if direction == "bearish" and c.low <= ind_v:
                touched += 1
            elif direction == "bullish" and c.high >= ind_v:
                touched += 1
        return touched >= min_c

    lv = _eval_operand(cond["left"], candles, ind_map, idx)
    if lv is None:
        return False
    if op == "between":
        return Decimal(str(cond["min_value"])) <= lv <= Decimal(str(cond["max_value"]))

    rv = _eval_operand(cond["right"], candles, ind_map, idx)
    if rv is None:
        return False
    if op == "gt":
        return lv > rv
    if op == "gte":
        return lv >= rv
    if op == "lt":
        return lv < rv
    if op == "lte":
        return lv <= rv
    if op in ("cross_above", "cross_below"):
        if idx < 1:
            return False
        plv = _eval_operand(cond["left"], candles, ind_map, idx - 1)
        prv = _eval_operand(cond["right"], candles, ind_map, idx - 1)
        if plv is None or prv is None:
            return False
        return (plv <= prv and lv > rv) if op == "cross_above" else (plv >= prv and lv < rv)
    return False


def _compute_proposed_stop(
    side: str,
    sl_cfg: dict[str, Any],
    candles: list[Candle],
    ind_map: dict[str, dict[str, list[Decimal | None]]],
    idx: int,
    symbol_spec: SymbolSpec,
) -> Decimal | None:
    entry_ref = candles[idx].close
    rtype = sl_cfg["rule_type"]

    if rtype == "atr_multiple":
        atr = ind_map[sl_cfg["atr_alias"]]["value"][idx]
        if atr is None or atr <= 0:
            return None
        dist = atr * Decimal(str(sl_cfg["atr_multiplier"]))
        stop = entry_ref - dist if side == "BUY" else entry_ref + dist
    else:
        lb = int(sl_cfg["structure_lookback_bars"])
        if idx < lb:
            return None
        window = candles[idx - lb : idx + 1]
        buf = Decimal("0")
        buf_mult = Decimal(str(sl_cfg.get("structure_buffer_atr", 0)))
        if buf_mult > 0 and sl_cfg.get("atr_alias"):
            atr = ind_map[sl_cfg["atr_alias"]]["value"][idx]
            if atr is None:
                return None
            buf = atr * buf_mult
        if side == "BUY":
            stop = min(c.low for c in window) - buf
        else:
            stop = max(c.high for c in window) + buf

    dist_points = abs(entry_ref - stop) / symbol_spec.point_size
    min_pts = Decimal(str(sl_cfg["min_stop_points"]))
    max_pts = Decimal(str(sl_cfg["max_stop_points"]))
    if dist_points < min_pts or dist_points > max_pts:
        return None
    if side == "BUY" and stop >= entry_ref:
        return None
    if side == "SELL" and stop <= entry_ref:
        return None
    return stop.quantize(symbol_spec.point_size)


def evaluate_strategy_signals(
    defn: dict[str, Any],
    candles: list[Candle],
    symbol_spec: SymbolSpec = DEFAULT_XAUUSD_SPEC,
) -> list[Signal]:
    """Evaluate a validated StrategyDefinition v1.1 across contiguous segments.

    Returns one Signal per completed candle (idempotent, strictly causal).
    """
    validation = validate_strategy_definition(defn)
    if not validation.valid:
        raise ValueError("Invalid StrategyDefinition: " + "; ".join(validation.errors))

    strategy_id = defn["strategy_id"]
    windows = parse_utc_windows(defn["session_filter"]["allowed_utc_windows"])
    exclude_rollover = bool(defn["session_filter"].get("exclude_rollover_22_01_utc", True))
    entry_cfg = defn["entry"]
    sl_cfg = defn["stop_loss"]
    htf_cfg = defn.get("higher_timeframe_bias", {"enabled": False})

    signals: list[Signal] = []

    # Protocol v1.2 (Condition D2): HTF bias persists across scheduled daily rollover ONLY;
    # still resets on weekend boundaries and unplanned data gaps. M5 indicators stay segment-isolated.
    htf_ema_by_epoch: dict[int, Decimal | None] = {}
    htf_slope_by_epoch: dict[int, Decimal | None] = {}
    if htf_cfg.get("enabled") and candles:
        htf_sec = HTF_SECONDS[htf_cfg["timeframe"]]
        he_all, hs_all = causal_htf_ema_bias(
            candles, htf_sec, int(htf_cfg["period"]), persist_across_rollover=True
        )
        for c, he_v, hs_v in zip(candles, he_all, hs_all):
            htf_ema_by_epoch[c.epoch_sec] = he_v
            htf_slope_by_epoch[c.epoch_sec] = hs_v

    for seg in split_into_segments(candles):
        ind_map = compute_indicator_map(seg, defn["indicators"], symbol_spec.point_size)

        htf_ema: list[Decimal | None] = [htf_ema_by_epoch.get(c.epoch_sec) for c in seg]
        htf_slope: list[Decimal | None] = [htf_slope_by_epoch.get(c.epoch_sec) for c in seg]

        # S2-B state machine resets at the start of every contiguous segment
        sm_state = "SCANNING"
        sm_dir: str | None = None
        sm_pb_count = 0
        sm_trigger_level: Decimal | None = None
        sm_win_bars = 0

        for i, candle in enumerate(seg):
            if not _in_session(candle, windows, exclude_rollover):
                sm_state = "SCANNING"
                sm_dir = None
                signals.append(Signal(strategy_id, candle.epoch_sec, candle.timestamp_utc, "HOLD", None, "outside_session"))
                continue

            side: str = "HOLD"
            rationale = "no_signal"

            if entry_cfg["evaluation_model"] == "condition_rules":
                long_ok = all(_eval_condition(c, seg, ind_map, i) for c in entry_cfg["long_conditions"])
                short_ok = all(_eval_condition(c, seg, ind_map, i) for c in entry_cfg["short_conditions"])

                if htf_cfg.get("enabled"):
                    he = htf_ema[i]
                    hs = htf_slope[i]
                    req_slope = bool(htf_cfg.get("require_slope_alignment", False))
                    if he is None or (req_slope and hs is None):
                        long_ok = False
                        short_ok = False
                    else:
                        if not (candle.close > he and (not req_slope or (hs is not None and hs > 0))):
                            long_ok = False
                        if not (candle.close < he and (not req_slope or (hs is not None and hs < 0))):
                            short_ok = False

                if long_ok and not short_ok:
                    side = "BUY"
                    rationale = "long_conditions_met"
                elif short_ok and not long_ok:
                    side = "SELL"
                    rationale = "short_conditions_met"

            else:
                # 4-phase pullback-window state machine: SCANNING -> ARMED -> WINDOW_OPEN -> ENTRY
                sm = entry_cfg["state_machine"]
                fast = ind_map[sm["fast_ema_alias"]]["value"][i]
                basket_vals = [ind_map[a]["value"][i] for a in sm["basket_ema_aliases"]]
                atr = ind_map[sm["atr_alias"]]["value"][i]
                slope_alias = sm.get("slope_alias")
                slope_val = ind_map[slope_alias]["value"][i] if slope_alias and slope_alias in ind_map else None

                if fast is None or atr is None or any(v is None for v in basket_vals):
                    sm_state = "SCANNING"
                    sm_dir = None
                else:
                    atr_pts = atr / symbol_spec.point_size
                    min_atr = Decimal(str(sm["min_atr_points"]))
                    min_slope = Decimal(str(sm["min_ema_slope_points"]))
                    b_list: list[Decimal] = [v for v in basket_vals if v is not None]
                    bull_aligned = fast > b_list[0] and all(b_list[k] > b_list[k + 1] for k in range(len(b_list) - 1))
                    bear_aligned = fast < b_list[0] and all(b_list[k] < b_list[k + 1] for k in range(len(b_list) - 1))

                    if atr_pts < min_atr:
                        sm_state = "SCANNING"
                        sm_dir = None
                    elif sm_state == "SCANNING":
                        slope_ok_bull = slope_val is None or slope_val >= min_slope
                        slope_ok_bear = slope_val is None or slope_val <= -min_slope
                        if bull_aligned and slope_ok_bull:
                            sm_state = "ARMED"
                            sm_dir = "BUY"
                            sm_pb_count = 0
                            sm_trigger_level = None
                        elif bear_aligned and slope_ok_bear:
                            sm_state = "ARMED"
                            sm_dir = "SELL"
                            sm_pb_count = 0
                            sm_trigger_level = None
                    elif sm_state == "ARMED":
                        if (sm_dir == "BUY" and not bull_aligned) or (sm_dir == "SELL" and not bear_aligned):
                            sm_state = "SCANNING"
                            sm_dir = None
                        else:
                            is_pb = (candle.close < candle.open) if sm_dir == "BUY" else (candle.close > candle.open)
                            if is_pb:
                                sm_pb_count += 1
                                if sm_dir == "BUY":
                                    sm_trigger_level = candle.high if sm_trigger_level is None else max(sm_trigger_level, candle.high)
                                else:
                                    sm_trigger_level = candle.low if sm_trigger_level is None else min(sm_trigger_level, candle.low)
                                if sm_pb_count > int(sm["pullback_max_bars"]):
                                    sm_state = "SCANNING"
                                    sm_dir = None
                                elif sm_pb_count >= int(sm["pullback_min_bars"]):
                                    sm_state = "WINDOW_OPEN"
                                    sm_win_bars = 0
                            else:
                                sm_pb_count = 0
                                sm_trigger_level = None
                    elif sm_state == "WINDOW_OPEN":
                        sm_win_bars += 1
                        if (sm_dir == "BUY" and not bull_aligned) or (sm_dir == "SELL" and not bear_aligned):
                            sm_state = "SCANNING"
                            sm_dir = None
                        elif sm_win_bars > int(sm["window_max_bars"]) or sm_trigger_level is None:
                            sm_state = "SCANNING"
                            sm_dir = None
                        else:
                            buf = atr * Decimal(str(sm["breakout_buffer_atr"]))
                            if sm_dir == "BUY" and candle.close > sm_trigger_level + buf:
                                side = "BUY"
                                rationale = "state_machine_entry_bullish_breakout"
                                sm_state = "SCANNING"
                                sm_dir = None
                            elif sm_dir == "SELL" and candle.close < sm_trigger_level - buf:
                                side = "SELL"
                                rationale = "state_machine_entry_bearish_breakout"
                                sm_state = "SCANNING"
                                sm_dir = None

            if side in ("BUY", "SELL"):
                stop = _compute_proposed_stop(side, sl_cfg, seg, ind_map, i, symbol_spec)
                if stop is None:
                    signals.append(Signal(strategy_id, candle.epoch_sec, candle.timestamp_utc, "HOLD", None, "stop_out_of_bounds"))
                else:
                    snap = {
                        alias: str(vals["value"][i])
                        for alias, vals in ind_map.items()
                        if "value" in vals and vals["value"][i] is not None
                    }
                    signals.append(Signal(strategy_id, candle.epoch_sec, candle.timestamp_utc, side, stop, rationale, snap))
            else:
                signals.append(Signal(strategy_id, candle.epoch_sec, candle.timestamp_utc, "HOLD", None, rationale))

    return signals
