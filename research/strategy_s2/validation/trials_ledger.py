"""Append-only trials ledger enforcing the 41-trial platform cap and Mode 1 user isolation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PLATFORM_MAX_TRIALS = 41  # 4 x (1 default + 8 variants) + (1 selector default + 4 variants)


def count_trials(ledger_path: Path) -> int:
    if not ledger_path.is_file():
        return 0
    with ledger_path.open("r", encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def append_trial(
    ledger_path: Path,
    *,
    protocol_sha256: str,
    dataset_sha256: str,
    strategy_id: str,
    config_sha256: str,
    partition: str,
    cost_tier_points: int,
    seed: int,
    metrics_summary: dict[str, Any],
    enforce_platform_cap: bool = True,
) -> int:
    """Append one immutable trial record; refuse if platform 41-trial cap would be exceeded."""
    current = count_trials(ledger_path)
    if enforce_platform_cap and current >= PLATFORM_MAX_TRIALS:
        raise RuntimeError(
            f"Hard trial cap reached ({current}/{PLATFORM_MAX_TRIALS}). "
            "Protocol v1.1 forbids additional trials without a new protocol version."
        )

    trial_id = current + 1
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "trial_id": trial_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "protocol_sha256": protocol_sha256,
        "dataset_sha256": dataset_sha256,
        "strategy_id": strategy_id,
        "config_sha256": config_sha256,
        "partition": partition,
        "cost_tier_points": cost_tier_points,
        "seed": seed,
        "prior_trials": "unknown",
        **metrics_summary,
    }
    with ledger_path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    return trial_id


def user_ledger_path(base_dir: Path, user_id: str) -> Path:
    """Amendment A7: Isolated per-user trials ledger for Mode 1 submissions."""
    safe = "".join(c for c in user_id if c.isalnum() or c in ("_", "-"))[:40]
    if not safe:
        raise ValueError("Invalid user_id for Mode 1 trials ledger")
    return base_dir / f"user_trials_ledger_{safe}.jsonl"
