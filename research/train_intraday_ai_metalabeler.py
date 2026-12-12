"""Purged Walk-Forward AI Meta-Labeler Training & Efficacy Test on 100,000 Real MT5 M5 Bars.

Strictly causal, zero lookahead, real per-bar MT5 spread_points + commission + slippage.
Compares:
  A) Current Bot Baseline (M15/M5 EMA alignment, fixed SL/TP)
  B) Upgraded Strategy (H1+M15 trend + M5 pullback-resume + London/NY + Section 7 +1R 50% partial & BE)
  C) Model B + Purged Walk-Forward L2-Logistic AI Meta-Labeler (strictly out-of-sample)

Outputs honest metrics against Baseline v1.1 Section 10 release gates and exports
the trained final model artifact with SHA-256 hash.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


DATA_PATH = Path(r"C:\xau-trading-data\XAUUSD_M5_raw.csv")
OUT_DIR = Path(r"c:\xau-trading-platform\results\intraday_ai")
COMMISSION_PER_OZ = 0.07   # $7/lot round-trip = $0.07/oz
SLIPPAGE_PER_OZ = 0.05     # $0.05/oz round-trip slippage allowance


def ema_array(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan, dtype=np.float64)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1.0)
    out[period - 1] = float(np.mean(values[:period]))
    for i in range(period, len(values)):
        out[i] = values[i] * k + out[i - 1] * (1.0 - k)
    return out


def atr_array(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    tr = np.zeros(n, dtype=np.float64)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    out = np.full(n, np.nan, dtype=np.float64)
    if n < period + 1:
        return out
    out[period] = float(np.mean(tr[1 : period + 1]))
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def rsi_array(close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < period + 1:
        return out
    diffs = np.diff(close)
    gains = np.where(diffs > 0, diffs, 0.0)
    losses = np.where(diffs < 0, -diffs, 0.0)
    avg_g = float(np.mean(gains[:period]))
    avg_l = float(np.mean(losses[:period]))
    out[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period + 1, n):
        avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
        avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def fit_l2_logistic(
    X: np.ndarray,
    y: np.ndarray,
    l2: float = 1.5,
    lr: float = 0.08,
    epochs: int = 450,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std = np.where(std < 1e-8, 1.0, std)
    Xs = np.clip((X - mean) / std, -5.0, 5.0)

    n, d = Xs.shape
    w = np.zeros(d, dtype=np.float64)
    b = float(math.log((y.mean() + 1e-4) / (1.0 - y.mean() + 1e-4)))

    for _ in range(epochs):
        z = np.clip(Xs @ w + b, -20.0, 20.0)
        p = 1.0 / (1.0 + np.exp(-z))
        err = p - y
        grad_w = (Xs.T @ err) / n + (l2 / n) * w
        grad_b = float(err.mean())
        w -= lr * grad_w
        b -= lr * grad_b

    return w, b, mean, std


def predict_l2_logistic(X: np.ndarray, w: np.ndarray, b: float, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    Xs = np.clip((X - mean) / std, -5.0, 5.0)
    z = np.clip(Xs @ w + b, -20.0, 20.0)
    return 1.0 / (1.0 + np.exp(-z))


def simulate_trade(
    idx: int,
    side: int,  # +1 BUY, -1 SELL
    open_arr: np.ndarray,
    high_arr: np.ndarray,
    low_arr: np.ndarray,
    close_arr: np.ndarray,
    spread_price_arr: np.ndarray,
    stop_dist: float,
    tp_mult: float,
    use_partial_be: bool,
    max_hold_bars: int = 36,
    cost_mult: float = 1.0,
) -> tuple[float, int, str]:
    """Causal next-bar-open entry, SL-first conservative tie-breaking, real spread + comm + slip."""
    n = len(close_arr)
    if idx + 2 >= n:
        return 0.0, idx, "EOF"

    entry_bar = idx + 1
    entry_px = open_arr[entry_bar]
    friction = (spread_price_arr[entry_bar] + COMMISSION_PER_OZ + SLIPPAGE_PER_OZ) * cost_mult

    sl = entry_px - side * stop_dist
    tp = entry_px + side * (stop_dist * tp_mult)
    one_r_target = entry_px + side * stop_dist
    be_stop = entry_px + side * (COMMISSION_PER_OZ * 1.2)

    partial_taken = False
    realized_r = 0.0
    rem_weight = 1.0

    end_bar = min(n - 1, entry_bar + max_hold_bars)
    for j in range(entry_bar, end_bar + 1):
        h = high_arr[j]
        l = low_arr[j]

        # 1. SL check FIRST (conservative tie-breaking)
        sl_hit = (l <= sl) if side == 1 else (h >= sl)
        if sl_hit:
            gross_pts = side * (sl - entry_px)
            net_r = (gross_pts - friction) / stop_dist
            realized_r += rem_weight * net_r
            return realized_r, j, ("BE_STOP" if partial_taken else "SL")

        # 2. +1R 50% partial close + move SL to breakeven-plus-costs (Section 7)
        if use_partial_be and not partial_taken:
            one_r_hit = (h >= one_r_target) if side == 1 else (l <= one_r_target)
            if one_r_hit:
                net_partial_r = (stop_dist - friction) / stop_dist
                realized_r += 0.5 * net_partial_r
                rem_weight = 0.5
                sl = be_stop
                partial_taken = True

        # 3. TP check
        tp_hit = (h >= tp) if side == 1 else (l <= tp)
        if tp_hit:
            gross_pts = side * (tp - entry_px)
            net_r = (gross_pts - friction) / stop_dist
            realized_r += rem_weight * net_r
            return realized_r, j, "TP"

    # Time stop exit at end_bar close
    gross_pts = side * (close_arr[end_bar] - entry_px)
    net_r = (gross_pts - friction) / stop_dist
    realized_r += rem_weight * net_r
    return realized_r, end_bar, "TIME"


def summarize_r(rs: list[float], risk_per_trade_pct: float = 0.01) -> dict[str, Any]:
    n = len(rs)
    if n == 0:
        return {"trades": 0, "win_rate_pct": 0.0, "scratch_pct": 0.0, "total_r": 0.0, "expectancy_r": 0.0, "profit_factor": 0.0, "max_dd_r": 0.0, "max_dd_pct_at_1pct_risk": 0.0}
    wins = [r for r in rs if r > 0.05]
    losses = [r for r in rs if r < -0.05]
    scratches = [r for r in rs if -0.05 <= r <= 0.05]
    gw = sum(r for r in rs if r > 0)
    gl = abs(sum(r for r in rs if r < 0))
    pf = round(gw / gl, 3) if gl > 0 else 999.0
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in rs:
        eq += r
        if eq > peak:
            peak = eq
        if peak - eq > max_dd:
            max_dd = peak - eq
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "scratches": len(scratches),
        "win_rate_pct": round(len(wins) / n * 100.0, 2),
        "scratch_pct": round(len(scratches) / n * 100.0, 2),
        "total_r": round(sum(rs), 2),
        "expectancy_r": round(sum(rs) / n, 4),
        "profit_factor": pf,
        "max_dd_r": round(max_dd, 2),
        "max_dd_pct_at_1pct_risk": round(max_dd * risk_per_trade_pct * 100.0, 2),
    }


def main() -> None:
    print("Loading 100,000 real MT5 XAUUSD M5 bars...")
    df = pd.read_csv(DATA_PATH)
    df["dt"] = pd.to_datetime(df["time_utc"], utc=True)
    df = df.sort_values("dt").reset_index(drop=True)

    open_a = df["open"].to_numpy(dtype=np.float64)
    high_a = df["high"].to_numpy(dtype=np.float64)
    low_a = df["low"].to_numpy(dtype=np.float64)
    close_a = df["close"].to_numpy(dtype=np.float64)
    spread_px = df["spread_points"].to_numpy(dtype=np.float64) * 0.01  # XAUUSD 2-digit point = $0.01
    hours = df["dt"].dt.hour.to_numpy()
    months = df["dt"].dt.strftime("%Y-%m").to_numpy()

    # Causal M5 indicators
    ema9_m5 = ema_array(close_a, 9)
    ema21_m5 = ema_array(close_a, 21)
    atr14_m5 = atr_array(high_a, low_a, close_a, 14)
    atr100_m5 = pd.Series(atr14_m5).rolling(100).mean().to_numpy()
    rsi14_m5 = rsi_array(close_a, 14)

    # Causal HTF M15 and H1 (strictly completed bars shifted by 1 HTF bar -> zero lookahead!)
    df_idx = df.set_index("dt")
    m15_df = df_idx["close"].resample("15min").last().dropna()
    m15_ema20 = pd.Series(ema_array(m15_df.to_numpy(), 20), index=m15_df.index).shift(1)
    m15_close_prev = m15_df.shift(1)

    h1_df = df_idx["close"].resample("1h").last().dropna()
    h1_ema50 = pd.Series(ema_array(h1_df.to_numpy(), 50), index=h1_df.index).shift(1)
    h1_close_prev = h1_df.shift(1)

    # Align causal HTF values back to M5 index via forward-fill (asof)
    m15_c = m15_close_prev.reindex(df["dt"], method="ffill").to_numpy()
    m15_e = m15_ema20.reindex(df["dt"], method="ffill").to_numpy()
    h1_c = h1_close_prev.reindex(df["dt"], method="ffill").to_numpy()
    h1_e = h1_ema50.reindex(df["dt"], method="ffill").to_numpy()

    n = len(df)

    # -------------------------------------------------------------------------
    # MODEL A: Current Bot Baseline (M15/M5 EMA alignment, fixed SL/TP 1.8R)
    # -------------------------------------------------------------------------
    model_a_rs: list[float] = []
    i = 200
    while i < n - 40:
        if np.isnan(m15_e[i]) or np.isnan(atr14_m5[i]) or atr14_m5[i] <= 0:
            i += 1
            continue
        side = 0
        if m15_c[i] > m15_e[i] and ema9_m5[i] > ema21_m5[i]:
            side = 1
        elif m15_c[i] < m15_e[i] and ema9_m5[i] < ema21_m5[i]:
            side = -1
        if side != 0:
            stop_dist = min(max(atr14_m5[i] * 1.2, 2.0), 4.5)
            r, exit_idx, _ = simulate_trade(i, side, open_a, high_a, low_a, close_a, spread_px, stop_dist, 1.8, False)
            model_a_rs.append(r)
            i = exit_idx + 2
        else:
            i += 1

    # -------------------------------------------------------------------------
    # MODEL B: Upgraded Strategy (H1+M15 Trend + M5 Pullback-Resume + London/NY + Section 7 +1R Partial & BE)
    # Also collects candidate trade feature matrix X and outcomes y for AI Meta-Labeler!
    # -------------------------------------------------------------------------
    feature_names = [
        "m15_trend_atr",
        "h1_trend_atr",
        "ema_spread_atr",
        "pullback_depth_atr",
        "atr_regime",
        "rsi_centered",
        "bar_body_ratio",
        "spread_to_atr",
    ]
    candidates: list[dict[str, Any]] = []
    i = 200
    while i < n - 40:
        if (
            np.isnan(h1_e[i])
            or np.isnan(m15_e[i])
            or np.isnan(atr14_m5[i])
            or np.isnan(atr100_m5[i])
            or np.isnan(rsi14_m5[i])
            or atr14_m5[i] <= 0
            or atr100_m5[i] <= 0
        ):
            i += 1
            continue

        # Active London + NY session filter (07:00 - 20:00 UTC)
        if not (7 <= hours[i] <= 20):
            i += 1
            continue

        atr_i = atr14_m5[i]
        side = 0
        # Pullback-Resume BUY: H1 & M15 uptrend, M5 EMA9 > EMA21, prev bar dipped into/below EMA9, current bar closes bullish above EMA9
        if (
            h1_c[i] > h1_e[i]
            and m15_c[i] > m15_e[i]
            and ema9_m5[i] > ema21_m5[i]
            and low_a[i] <= ema9_m5[i] + 0.15 * atr_i
            and close_a[i] > ema9_m5[i]
            and close_a[i] > open_a[i]
        ):
            side = 1
        elif (
            h1_c[i] < h1_e[i]
            and m15_c[i] < m15_e[i]
            and ema9_m5[i] < ema21_m5[i]
            and high_a[i] >= ema9_m5[i] - 0.15 * atr_i
            and close_a[i] < ema9_m5[i]
            and close_a[i] < open_a[i]
        ):
            side = -1

        if side != 0:
            stop_dist = min(max(atr_i * 1.5, 2.5), 8.0)
            r_1x, exit_idx, exit_reason = simulate_trade(
                i, side, open_a, high_a, low_a, close_a, spread_px, stop_dist, 2.2, True, max_hold_bars=36, cost_mult=1.0
            )
            r_2x, _, _ = simulate_trade(
                i, side, open_a, high_a, low_a, close_a, spread_px, stop_dist, 2.2, True, max_hold_bars=36, cost_mult=2.0
            )
            bar_rng = max(high_a[i] - low_a[i], 1e-6)
            feats = [
                side * (m15_c[i] - m15_e[i]) / atr_i,
                side * (h1_c[i] - h1_e[i]) / atr_i,
                side * (ema9_m5[i] - ema21_m5[i]) / atr_i,
                side * (close_a[i] - ema21_m5[i]) / atr_i,
                atr_i / atr100_m5[i],
                side * (rsi14_m5[i] - 50.0) / 25.0,
                side * (close_a[i] - open_a[i]) / bar_rng,
                spread_px[i] / atr_i,
            ]
            candidates.append(
                {
                    "idx": i,
                    "exit_idx": exit_idx,
                    "month": str(months[i]),
                    "side": side,
                    "r_1x": r_1x,
                    "r_2x": r_2x,
                    "label": 1.0 if r_1x > 0.0 else 0.0,
                    "exit_reason": exit_reason,
                    "features": feats,
                }
            )
            i = exit_idx + 3
        else:
            i += 1

    # -------------------------------------------------------------------------
    # MODEL C: Purged Expanding Walk-Forward AI Meta-Labeler (Strict OOS)
    # Train on all months < M (with 288-bar = 1-day purge gap), predict on month M
    # -------------------------------------------------------------------------
    unique_months = sorted({c["month"] for c in candidates})
    warmup_months = unique_months[:4]  # First 4 months strictly for initial AI training
    oos_months = unique_months[4:]

    oos_base_1x: list[float] = []
    oos_ai_1x: list[float] = []
    oos_ai_2x: list[float] = []
    oos_probs: list[float] = []
    oos_labels: list[float] = []

    for test_m in oos_months:
        test_rows = [c for c in candidates if c["month"] == test_m]
        if not test_rows:
            continue
        first_test_idx = test_rows[0]["idx"]
        # Purge gap of 288 M5 bars (24 hours) so zero training trades overlap test window
        train_rows = [c for c in candidates if c["month"] < test_m and c["exit_idx"] < first_test_idx - 288]
        if len(train_rows) < 60:
            continue

        X_tr = np.array([c["features"] for c in train_rows], dtype=np.float64)
        y_tr = np.array([c["label"] for c in train_rows], dtype=np.float64)
        w, b, mean, std = fit_l2_logistic(X_tr, y_tr, l2=2.0)

        # Calibrated threshold: take trades above training base rate + small quality margin
        base_rate = float(y_tr.mean())
        threshold = max(0.50, base_rate + 0.03)

        X_te = np.array([c["features"] for c in test_rows], dtype=np.float64)
        probs = predict_l2_logistic(X_te, w, b, mean, std)

        for row, prob in zip(test_rows, probs):
            oos_base_1x.append(row["r_1x"])
            oos_probs.append(float(prob))
            oos_labels.append(float(row["label"]))
            if prob >= threshold:
                oos_ai_1x.append(row["r_1x"])
                oos_ai_2x.append(row["r_2x"])

    # Fit final production artifact on all candidates (for export & feature inspection)
    X_all = np.array([c["features"] for c in candidates], dtype=np.float64)
    y_all = np.array([c["label"] for c in candidates], dtype=np.float64)
    w_fin, b_fin, mean_fin, std_fin = fit_l2_logistic(X_all, y_all, l2=2.0)

    # Summary metrics
    sum_a = summarize_r(model_a_rs)
    sum_b_all = summarize_r([c["r_1x"] for c in candidates])
    sum_b_oos = summarize_r(oos_base_1x)
    sum_c_oos = summarize_r(oos_ai_1x)
    sum_c_2x = summarize_r(oos_ai_2x)

    # Simple ROC-AUC on OOS predictions
    pos_p = [p for p, y in zip(oos_probs, oos_labels) if y == 1.0]
    neg_p = [p for p, y in zip(oos_probs, oos_labels) if y == 0.0]
    auc = 0.5
    if pos_p and neg_p:
        wins_pair = sum(1.0 if pp > np_ else (0.5 if pp == np_ else 0.0) for pp in pos_p for np_ in neg_p)
        auc = round(wins_pair / (len(pos_p) * len(neg_p)), 4)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "dataset": {
            "path": str(DATA_PATH),
            "m5_bars": int(n),
            "start_utc": str(df["time_utc"].iloc[0]),
            "end_utc": str(df["time_utc"].iloc[-1]),
            "warmup_months": warmup_months,
            "oos_months": oos_months,
        },
        "model_a_current_bot_baseline": sum_a,
        "model_b_upgraded_pullback_section7_all": sum_b_all,
        "model_b_upgraded_pullback_section7_oos": sum_b_oos,
        "model_c_ai_metalabeler_oos_1x_cost": sum_c_oos,
        "model_c_ai_metalabeler_oos_2x_cost": sum_c_2x,
        "ai_oos_roc_auc": auc,
        "section10_gates_model_c_oos": {
            "G1_min_trades_300": bool(sum_c_oos["trades"] >= 300),
            "G2_profit_factor_ge_1.5": bool(sum_c_oos["profit_factor"] >= 1.5),
            "G3_max_dd_le_8pct_at_1pct_risk": bool(sum_c_oos["max_dd_pct_at_1pct_risk"] <= 8.0),
            "G4_2x_cost_positive": bool(sum_c_2x["expectancy_r"] > 0.0),
        },
        "trained_model_artifact": {
            "feature_names": feature_names,
            "weights": {k: round(float(v), 6) for k, v in zip(feature_names, w_fin)},
            "bias": round(float(b_fin), 6),
            "mean": {k: round(float(v), 6) for k, v in zip(feature_names, mean_fin)},
            "std": {k: round(float(v), 6) for k, v in zip(feature_names, std_fin)},
            "base_rate": round(float(y_all.mean()), 4),
            "recommended_threshold": round(max(0.50, float(y_all.mean()) + 0.03), 4),
        },
    }

    report_path = OUT_DIR / "intraday_ai_training_report.json"
    raw_json = json.dumps(report, indent=2)
    report_path.write_text(raw_json, encoding="utf-8")
    sha = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()[:16]

    print(f"\n=== PURGED WALK-FORWARD AI TRAINING RESULTS (100,000 REAL MT5 M5 BARS) ===")
    print(f"Window: {report['dataset']['start_utc']} -> {report['dataset']['end_utc']} | OOS Months: {len(oos_months)}")
    print(f"Model A (Current Bot Baseline, no AI)       : trades={sum_a['trades']:>4} | WR={sum_a['win_rate_pct']:>5.1f}% | PF={sum_a['profit_factor']:>5.2f} | Net={sum_a['total_r']:>+7.2f}R | Exp={sum_a['expectancy_r']:>+.4f}R | MaxDD={sum_a['max_dd_r']:>5.2f}R")
    print(f"Model B (Pullback + Sec7 Partial/BE, OOS)   : trades={sum_b_oos['trades']:>4} | WR={sum_b_oos['win_rate_pct']:>5.1f}% | PF={sum_b_oos['profit_factor']:>5.2f} | Net={sum_b_oos['total_r']:>+7.2f}R | Exp={sum_b_oos['expectancy_r']:>+.4f}R | MaxDD={sum_b_oos['max_dd_r']:>5.2f}R")
    print(f"Model C (Model B + Trained AI Filter, OOS)  : trades={sum_c_oos['trades']:>4} | WR={sum_c_oos['win_rate_pct']:>5.1f}% | PF={sum_c_oos['profit_factor']:>5.2f} | Net={sum_c_oos['total_r']:>+7.2f}R | Exp={sum_c_oos['expectancy_r']:>+.4f}R | MaxDD={sum_c_oos['max_dd_r']:>5.2f}R")
    print(f"Model C (2x Cost Stress Test, OOS)          : trades={sum_c_2x['trades']:>4} | WR={sum_c_2x['win_rate_pct']:>5.1f}% | PF={sum_c_2x['profit_factor']:>5.2f} | Net={sum_c_2x['total_r']:>+7.2f}R | Exp={sum_c_2x['expectancy_r']:>+.4f}R")
    print(f"AI Out-of-Sample ROC-AUC: {auc:.4f}")
    print(f"Trained Feature Weights: {report['trained_model_artifact']['weights']}")
    print(f"Section 10 Gates (Model C OOS): {report['section10_gates_model_c_oos']}")
    print(f"Saved report & trained weights -> {report_path} (sha256:{sha})")


if __name__ == "__main__":
    main()
