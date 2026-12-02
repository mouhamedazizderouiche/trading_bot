"""CLI runner for Condition C5: immutable signal-count-only audit (zero P&L, no OOS)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from research.strategy_s2.data_loader import (
    DEFAULT_DATASET_PATH,
    EXPECTED_DATASET_SHA256,
    load_partition_candles,
    sha256_file,
)
from research.strategy_s2.library import ALLOWLISTED_LIBRARY_IDS, load_library_strategy
from research.strategy_s2.validation.signal_audit import (
    SignalCountAuditRow,
    pool_signal_audit_rows,
    run_signal_count_audit,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST = REPO_ROOT / "docs" / "s2" / "MANIFEST_v1.2.sha256"
DEFAULT_OUT_DIR = REPO_ROOT / "results" / "s2" / "audit_signal_counts_v1_2"
PEEKING_LOG = REPO_ROOT / "results" / "s2" / "peeking_log.jsonl"


def _git_output(args: list[str]) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()


def _verify_manifest(manifest_path: Path) -> str:
    lines = [l.strip() for l in manifest_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        actual = sha256_file(REPO_ROOT / rel_path)
        if actual != expected:
            raise RuntimeError(f"Manifest mismatch for {rel_path}: expected {expected}, got {actual}")
    return sha256_file(manifest_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Signal-count-only audit (zero P&L, no OOS)")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--event", type=str, default="signal_count_audit_v1.2")
    args = parser.parse_args()

    # Verify S2 tree is clean (no uncommitted edits in docs/s2 or research/strategy_s2)
    dirty = _git_output(["status", "--porcelain", "--", "docs/s2", "research/strategy_s2"])
    if dirty:
        raise SystemExit(f"REFUSED: uncommitted changes in docs/s2 or research/strategy_s2:\n{dirty}")

    commit_hash = _git_output(["rev-parse", "HEAD"])
    manifest_sha = _verify_manifest(args.manifest)
    dataset_sha = sha256_file(DEFAULT_DATASET_PATH)
    if dataset_sha != EXPECTED_DATASET_SHA256:
        raise SystemExit(f"Dataset SHA-256 mismatch: {dataset_sha}")

    # Load ONLY training and validation (OOS is strictly untouched)
    train_candles = load_partition_candles("training")
    val_candles = load_partition_candles("validation")

    rows: list[SignalCountAuditRow] = []
    for sid in ALLOWLISTED_LIBRARY_IDS:
        defn = load_library_strategy(sid)
        tr = run_signal_count_audit(defn, train_candles, "training")
        va = run_signal_count_audit(defn, val_candles, "validation")
        po = pool_signal_audit_rows(tr, va)
        rows.extend([tr, va, po])

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "signal_count_audit.csv"
    json_path = out_dir / "signal_count_audit.json"
    meta_path = out_dir / "metadata.json"
    sums_path = out_dir / "SHA256SUMS.txt"

    fieldnames = list(rows[0].to_dict().keys())
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r.to_dict())

    json_path.write_text(
        json.dumps([r.to_dict() for r in rows], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    meta = {
        "audit_type": "signal_count_only_no_pnl",
        "timestamp_utc": now_iso,
        "git_commit": commit_hash,
        "manifest_file": str(args.manifest.relative_to(REPO_ROOT)).replace("\\", "/"),
        "manifest_sha256": manifest_sha,
        "dataset_path": str(DEFAULT_DATASET_PATH),
        "dataset_sha256": dataset_sha,
        "partitions_read": ["training", "validation"],
        "oos_touched": False,
        "trial_budget_consumed": 0,
        "python_version": sys.version,
        "platform": platform.platform(),
    }
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    sum_lines = []
    for p in (csv_path, json_path, meta_path):
        sum_lines.append(f"{sha256_file(p)}  {p.name}")
    sums_path.write_text("\n".join(sum_lines) + "\n", encoding="utf-8", newline="\n")

    # Append to peeking log (Condition C3 / D4)
    PEEKING_LOG.parent.mkdir(parents=True, exist_ok=True)
    peeking_entry = {
        "event": args.event,
        "timestamp_utc": now_iso,
        "git_commit": commit_hash,
        "dataset_sha256": dataset_sha,
        "output_csv_sha256": sha256_file(csv_path),
        "output_json_sha256": sha256_file(json_path),
        "partitions": ["training", "validation"],
        "oos_touched": False,
    }
    with PEEKING_LOG.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(peeking_entry, sort_keys=True) + "\n")

    print(f"Wrote immutable audit to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
