"""Phase 3b TRAINING-ONLY runner (Protocol Addendum v1.2.1 — Conditions E1–E7).

1. Aborts if docs/s2 or research/strategy_s2 is dirty, or MANIFEST_v1.2.1.sha256 fails.
2. Runs E1 synthetic self-test FIRST; aborts if any synthetic check fails.
3. Evaluates ONLY Training (2025-06-20 -> 2026-04-01) for default configs of
   s2_a (DIAGNOSTIC ONLY), s2_b, s2_c (3 trials total; s2_d excluded).
4. Validation and OOS are NEVER touched.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from research.strategy_s2.data_loader import (
    DEFAULT_DATASET_PATH,
    EXPECTED_DATASET_SHA256,
    load_partition_candles,
    sha256_file,
)
from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.library import ACTIVE_LIBRARY_IDS, load_library_strategy
from research.strategy_s2.schema_validator import canonical_config_sha256
from research.strategy_s2.validation.controls import (
    evaluate_matched_random_and_drift_controls,
    make_direction_placebo_signals,
)
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.metrics import DEFAULT_SEED, compute_metrics
from research.strategy_s2.validation.simulator import simulate_trades
from research.strategy_s2.validation.synthetic_selftest import run_synthetic_selftest
from research.strategy_s2.validation.trials_ledger import append_trial

REPO_ROOT = Path(__file__).resolve().parents[3]
MANIFEST_PATH = REPO_ROOT / "docs" / "s2" / "MANIFEST_v1.2.1.sha256"
PROTOCOL_DOC = REPO_ROOT / "docs" / "s2" / "04_validation_protocol_v1_2_1_addendum.md"
OUT_DIR = REPO_ROOT / "results" / "s2" / "phase3b_train_v1_2_1"
TRIALS_LEDGER = REPO_ROOT / "results" / "s2" / "trials_ledger.jsonl"
MAX_SINGLE_MONTH_SHARE_PCT = Decimal("50.00")


def _git(args: list[str]) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()


def _verify_manifest() -> str:
    lines = [l.strip() for l in MANIFEST_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        actual = sha256_file(REPO_ROOT / rel_path)
        if actual != expected:
            raise RuntimeError(f"Manifest v1.2.1 mismatch for {rel_path}")
    return sha256_file(MANIFEST_PATH)


def main() -> int:
    # E7: Abort if S2 tree is dirty
    dirty = _git(["status", "--porcelain", "--", "docs/s2", "research/strategy_s2"])
    if dirty:
        raise SystemExit(f"ABORTED (E7): uncommitted changes in docs/s2 or research/strategy_s2:\n{dirty}")

    commit_hash = _git(["rev-parse", "HEAD"])
    manifest_sha = _verify_manifest()
    protocol_sha = sha256_file(PROTOCOL_DOC)
    dataset_sha = sha256_file(DEFAULT_DATASET_PATH)
    if dataset_sha != EXPECTED_DATASET_SHA256:
        raise SystemExit(f"Dataset SHA-256 mismatch: {dataset_sha}")

    # E1: Synthetic self-test BEFORE any real data
    e1 = run_synthetic_selftest(seeds=(20261128, 20261202))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    e1_path = OUT_DIR / "e1_selftest.json"
    e1_path.write_text(json.dumps({"passed": e1.passed, **e1.details}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if not e1.passed:
        raise SystemExit(f"ABORTED (E1): Synthetic harness self-test FAILED. See {e1_path}")

    # Load TRAINING ONLY (Validation & OOS strictly untouched)
    train_candles = load_partition_candles("training")

    summary_rows: list[dict[str, Any]] = []
    full_report: dict[str, Any] = {}

    for sid in ACTIVE_LIBRARY_IDS:
        defn = load_library_strategy(sid)
        cfg_sha = canonical_config_sha256(defn)
        signals = evaluate_strategy_signals(defn, train_candles)

        tier_results: dict[str, Any] = {}
        trades_25 = []
        metrics_25 = None

        for tier_key, cm in (
            ("15pt", CostModel(spread_points=15)),
            ("25pt", CostModel(spread_points=25)),
            ("35pt", CostModel(spread_points=35)),
            ("25pt_rollover_2x", CostModel(spread_points=25, double_spread_in_rollover=True)),
        ):
            trades = simulate_trades(defn, train_candles, signals, cm)
            m = compute_metrics(trades, bootstrap_draws=2000, seed=DEFAULT_SEED, trials_counted=3)
            tier_results[tier_key] = {
                "trade_count": m.trade_count,
                "wins": m.wins,
                "losses": m.losses,
                "scratches": m.scratches,
                "gap_interrupted": m.gap_interrupted_count,
                "calendar_close": m.calendar_close_count,
                "net_expectancy_r": str(m.net_expectancy_r),
                "block_ci95_low_r": str(m.block_ci95_low_r),
                "block_ci95_high_r": str(m.block_ci95_high_r),
                "plain_ci95_low_r": str(m.ci95_low_r),
                "plain_ci95_high_r": str(m.ci95_high_r),
                "profit_factor": str(m.net_profit_factor),
                "max_drawdown_pct": str(m.max_drawdown_pct),
                "win_rate_pct": str(m.win_rate_pct),
                "avg_win_r": str(m.avg_win_r),
                "avg_loss_r": str(m.avg_loss_r),
                "avg_win_to_loss": str(m.avg_win_to_loss),
                "median_stop_points": str(m.median_stop_points),
                "total_cost_pct_of_gross_r": str(m.total_cost_pct_of_gross_r) if m.total_cost_pct_of_gross_r is not None else "n/a",
                "max_single_month_share_pct": str(m.max_single_month_share_pct) if m.max_single_month_share_pct is not None else "n/a",
                "sharpe_per_trade": str(m.sharpe_per_trade),
                "dsr_prob": str(m.deflated_sharpe_prob),
                "trials_counted": m.trials_counted,
                "prior_trials": m.prior_trials,
            }
            if tier_key == "25pt":
                trades_25 = trades
                metrics_25 = m

        assert metrics_25 is not None
        cm25 = CostModel(spread_points=25)

        # E2: Separate BUY and SELL metrics at 25-pt gate tier
        buy_trades = [t for t in trades_25 if t.side == "BUY"]
        sell_trades = [t for t in trades_25 if t.side == "SELL"]
        buy_m = compute_metrics(buy_trades, bootstrap_draws=1000, seed=DEFAULT_SEED, trials_counted=3)
        sell_m = compute_metrics(sell_trades, bootstrap_draws=1000, seed=DEFAULT_SEED, trials_counted=3)

        # E2: Matched random-entry & same-side drift benchmark + direction placebo at 25-pt tier
        matched_ctrl = evaluate_matched_random_and_drift_controls(
            train_candles, trades_25, cm25, draws=100, seed=DEFAULT_SEED
        )
        placebo_sigs = make_direction_placebo_signals(train_candles, signals)
        placebo_trades = simulate_trades(defn, train_candles, placebo_sigs, cm25)
        placebo_m = compute_metrics(placebo_trades, bootstrap_draws=500, seed=DEFAULT_SEED, trials_counted=3)

        # E6 Decision Table
        net_35 = Decimal(tier_results["35pt"]["net_expectancy_r"])
        month_ok = (
            metrics_25.max_single_month_share_pct is not None
            and metrics_25.max_single_month_share_pct <= MAX_SINGLE_MONTH_SHARE_PCT
        )
        passes_train_advance = (
            metrics_25.trade_count > 0
            and metrics_25.block_ci95_low_r > Decimal("0")
            and metrics_25.net_expectancy_r > matched_ctrl.random_p95_net_r
            and metrics_25.net_expectancy_r > placebo_m.net_expectancy_r
            and month_ok
            and net_35 > Decimal("0")
        )

        if sid == "s2_a_trend_pullback":
            verdict = "DIAGNOSTIC ONLY (CAPPED AT INCONCLUSIVE)"
            advance_to_validation = False
        elif passes_train_advance:
            verdict = "ADVANCE CANDIDATE (TRAIN — AWAITING APPROVAL)"
            advance_to_validation = True
        else:
            verdict = "NO EDGE FOUND"
            advance_to_validation = False

        # Append 1 trial to trials_ledger.jsonl (3 trials total across s2_a, s2_b, s2_c)
        trial_id = append_trial(
            TRIALS_LEDGER,
            protocol_sha256=protocol_sha,
            dataset_sha256=dataset_sha,
            strategy_id=sid,
            config_sha256=cfg_sha,
            partition="training",
            cost_tier_points=25,
            seed=DEFAULT_SEED,
            metrics_summary={
                "trade_count": metrics_25.trade_count,
                "net_expectancy_r": str(metrics_25.net_expectancy_r),
                "block_ci95_low_r": str(metrics_25.block_ci95_low_r),
                "block_ci95_high_r": str(metrics_25.block_ci95_high_r),
                "profit_factor": str(metrics_25.net_profit_factor),
                "max_drawdown_pct": str(metrics_25.max_drawdown_pct),
                "verdict": verdict,
            },
        )

        full_report[sid] = {
            "trial_id": trial_id,
            "config_sha256": cfg_sha,
            "conditional_label": metrics_25.conditional_label,
            "verdict": verdict,
            "advance_to_validation": advance_to_validation,
            "tiers": tier_results,
            "buy_25pt": {
                "trades": buy_m.trade_count,
                "net_expectancy_r": str(buy_m.net_expectancy_r),
                "block_ci95": [str(buy_m.block_ci95_low_r), str(buy_m.block_ci95_high_r)],
                "win_rate_pct": str(buy_m.win_rate_pct),
            },
            "sell_25pt": {
                "trades": sell_m.trade_count,
                "net_expectancy_r": str(sell_m.net_expectancy_r),
                "block_ci95": [str(sell_m.block_ci95_low_r), str(sell_m.block_ci95_high_r)],
                "win_rate_pct": str(sell_m.win_rate_pct),
            },
            "controls_25pt": {
                "matched_random_draws": matched_ctrl.draws,
                "matched_random_mean_net_r": str(matched_ctrl.random_mean_net_r),
                "matched_random_p95_net_r": str(matched_ctrl.random_p95_net_r),
                "same_side_drift_gross_r": str(matched_ctrl.same_side_drift_gross_r),
                "same_side_drift_net_r": str(matched_ctrl.same_side_drift_net_r),
                "direction_placebo_trades": placebo_m.trade_count,
                "direction_placebo_net_r": str(placebo_m.net_expectancy_r),
            },
        }

        for tk in ("15pt", "25pt", "35pt", "25pt_rollover_2x"):
            tr = tier_results[tk]
            summary_rows.append({
                "strategy_id": sid,
                "tier": tk,
                "verdict": verdict,
                **tr,
            })

    # Write immutable outputs
    csv_path = OUT_DIR / "train_summary.csv"
    json_path = OUT_DIR / "train_summary.json"
    meta_path = OUT_DIR / "metadata.json"
    sums_path = OUT_DIR / "SHA256SUMS.txt"

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    json_path.write_text(json.dumps(full_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    meta = {
        "stage": "phase3b_training_only",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit_hash,
        "manifest_file": "docs/s2/MANIFEST_v1.2.1.sha256",
        "manifest_sha256": manifest_sha,
        "protocol_sha256": protocol_sha,
        "dataset_sha256": dataset_sha,
        "partition": "training",
        "validation_touched": False,
        "oos_touched": False,
        "s2_d_status": "NOT TESTABLE (excluded, 0 trials)",
        "python_version": sys.version,
        "platform": platform.platform(),
    }
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    sums = [f"{sha256_file(p)}  {p.name}" for p in (e1_path, csv_path, json_path, meta_path)]
    sums_path.write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")

    print(f"Phase 3b Training complete -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
