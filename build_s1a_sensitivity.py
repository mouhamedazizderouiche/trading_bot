#!/usr/bin/env python3
"""Offline S1-A M1-M5 sensitivity measurements.

Reads immutable S1 outputs and the classified S1-A gap inventory. Writes a
new, self-contained result directory. Does not connect to MT5 or modify inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable

import pandas as pd

ACTIONS = {"BUY", "SELL", "HOLD"}
CHECKPOINTS = (1, 3, 6, 12)
PARTITIONS = ("training", "validation")
PARTITION_ENDS = {
    "training": pd.Timestamp("2026-04-01T00:00:00Z"),
    "validation": pd.Timestamp("2026-08-01T00:00:00Z"),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_utc(value: str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        raise ValueError(f"Timestamp lacks timezone: {value}")
    return ts.tz_convert("UTC")


def validate_inputs(train: pd.DataFrame, validation: pd.DataFrame,
                    inventory: pd.DataFrame) -> None:
    required_signal = {
        "partition", "segment", "timestamp_utc", "action",
        "fast_sma", "slow_sma", "previous_fast_sma", "previous_slow_sma",
    }
    required_gap = {
        "gap_id", "start_utc", "end_utc", "classification",
        "duration_class", "partition_start", "partition_end",
    }
    for name, frame, required in (
        ("training", train, required_signal),
        ("validation", validation, required_signal),
        ("inventory", inventory, required_gap),
    ):
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f"{name}: missing columns: {sorted(missing)}")

    for name, frame in (("training", train), ("validation", validation)):
        if frame.empty:
            raise ValueError(f"{name}: signal CSV is empty")
        actions = set(frame["action"].astype(str).str.upper().unique())
        if not actions <= ACTIONS:
            raise ValueError(f"{name}: unexpected actions: {sorted(actions - ACTIONS)}")
        if frame["timestamp_utc"].duplicated().any():
            raise ValueError(f"{name}: duplicate timestamp_utc")
        if not frame["partition"].astype(str).eq(name).all():
            raise ValueError(f"{name}: partition column does not match input")
        for segment, group in frame.groupby("segment", sort=False):
            times = [parse_utc(x) for x in group["timestamp_utc"]]
            if times != sorted(times):
                raise ValueError(f"{name}: segment {segment} is not chronological")
            if any((b - a).total_seconds() != 300 for a, b in zip(times, times[1:])):
                raise ValueError(f"{name}: segment {segment} has non-300s step")


def gap_is_fully_contained(gap: pd.Series, partition: str) -> bool:
    return (str(gap["partition_start"]) == partition and
            str(gap["partition_end"]) == partition)


def classify_unmapped(gap: pd.Series, inventory: pd.DataFrame,
                      partition: str, expected: pd.Timestamp) -> str:
    end = parse_utc(gap["end_utc"])
    later = inventory[
        inventory["start_utc"].map(parse_utc) >= end
    ].copy()
    if not later.empty:
        later["_start_utc_parsed"] = later["start_utc"].map(parse_utc)
        next_gap = later.sort_values("_start_utc_parsed").iloc[0]
        if next_gap["_start_utc_parsed"] <= expected:
            return "INTERRUPTED_DURING_WARMUP"
    if expected >= PARTITION_ENDS[partition]:
        return "INSUFFICIENT_DATA_AT_PARTITION_END"
    return "UNRESOLVED"


def build_gap_windows(
    signal_frames: dict[str, pd.DataFrame],
    inventory: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, list[pd.DataFrame]]]:
    output: list[dict] = []
    windows_by_partition: dict[str, list[pd.DataFrame]] = {
        "training": [], "validation": []
    }

    for partition in PARTITIONS:
        frame = signal_frames[partition].copy()
        frame["timestamp_utc"] = frame["timestamp_utc"].astype(str)
        by_timestamp = {row["timestamp_utc"]: row
                        for _, row in frame.iterrows()}
        by_segment = {
            str(segment): group.sort_values("timestamp_utc").reset_index(drop=True)
            for segment, group in frame.groupby("segment", sort=False)
        }

        gaps = inventory[
            inventory.apply(lambda g: gap_is_fully_contained(g, partition), axis=1)
        ].copy()

        for _, gap in gaps.iterrows():
            end = parse_utc(gap["end_utc"])
            expected = end + pd.Timedelta(seconds=9000)
            expected_text = expected.isoformat()
            matched_row = by_timestamp.get(expected_text)

            base = {
                "partition": partition,
                "gap_id": str(gap["gap_id"]),
                "classification": str(gap["classification"]),
                "duration_class": str(gap["duration_class"]),
                "gap_end_utc": end.isoformat(),
                "expected_first_evaluable_utc": expected_text,
            }

            if matched_row is None:
                status = classify_unmapped(gap, inventory, partition, expected)
                output.append({
                    **base, "mapping_status": status, "segment": "",
                    "available_observations": 0, "first12_complete": False,
                    "buy": 0, "sell": 0, "hold": 0, "directional": 0,
                })
                continue

            segment_key = str(matched_row["segment"])
            segment_rows = by_segment[segment_key]
            positions = segment_rows.index[
                segment_rows["timestamp_utc"].astype(str) == expected_text
            ].tolist()
            if len(positions) != 1:
                raise ValueError(
                    f"{partition}/{gap['gap_id']}: expected timestamp is not unique"
                )
            start_idx = positions[0]
            window = segment_rows.iloc[start_idx:start_idx + 12].copy()
            if window.empty or str(window.iloc[0]["timestamp_utc"]) != expected_text:
                raise ValueError(f"{gap['gap_id']}: invalid post-gap window")
            if len(window) > 1:
                ts = [parse_utc(x) for x in window["timestamp_utc"]]
                if any((b - a).total_seconds() != 300 for a, b in zip(ts, ts[1:])):
                    raise ValueError(f"{gap['gap_id']}: window crosses a segment break")

            actions = window["action"].astype(str).str.upper()
            counts = Counter(actions)
            output.append({
                **base, "mapping_status": "MAPPED", "segment": segment_key,
                "available_observations": len(window),
                "first12_complete": len(window) == 12,
                "buy": counts["BUY"], "sell": counts["SELL"],
                "hold": counts["HOLD"],
                "directional": counts["BUY"] + counts["SELL"],
            })
            windows_by_partition[partition].append(
                window.assign(gap_id=str(gap["gap_id"]),
                              classification=str(gap["classification"]),
                              duration_class=str(gap["duration_class"]))
            )

    result = pd.DataFrame(output)
    if result["gap_id"].duplicated().any():
        raise ValueError("Gap inventory produced duplicate gap IDs")
    return result, windows_by_partition


def safe_pct(numerator: int, denominator: int, n_gaps: int,
             directional_signals: int) -> float | None:
    if denominator <= 0 or n_gaps < 5 or directional_signals < 20:
        return None
    return round(100.0 * numerator / denominator, 6)


def summarize_actions(frame: pd.DataFrame, group_cols: list[str],
                      min_gap_count: int = 5) -> pd.DataFrame:
    rows = []
    grouper = group_cols[0] if len(group_cols) == 1 else group_cols
    for key, group in frame.groupby(grouper, dropna=False, sort=True):
        if not isinstance(key, tuple):
            key = (key,)
        key_values = dict(zip(group_cols, key))
        actions = group["action"].astype(str).str.upper()
        counts = Counter(actions)
        n_obs = len(group)
        n_gaps = group["gap_id"].nunique()
        directional = counts["BUY"] + counts["SELL"]
        row = {
            **key_values, "n_gaps": int(n_gaps), "n_observations": int(n_obs),
            "buy": counts["BUY"], "sell": counts["SELL"], "hold": counts["HOLD"],
            "directional": directional,
            "buy_pct": safe_pct(counts["BUY"], n_obs, n_gaps, directional),
            "sell_pct": safe_pct(counts["SELL"], n_obs, n_gaps, directional),
            "hold_pct": safe_pct(counts["HOLD"], n_obs, n_gaps, directional),
            "directional_pct": safe_pct(directional, n_obs, n_gaps, directional),
        }
        rows.append(row)
    return pd.DataFrame(rows)


def build_measurements(
    gap_windows: pd.DataFrame,
    windows: dict[str, list[pd.DataFrame]],
    signal_frames: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    m1_rows = []
    m2_frames = []
    m3_frames = []
    m4_rows = []

    for partition in PARTITIONS:
        eligible = [w for w in windows[partition]]
        if eligible:
            all_windows = pd.concat(eligible, ignore_index=True)
        else:
            all_windows = pd.DataFrame(columns=["action", "gap_id", "classification",
                                                "duration_class"])
        for checkpoint in CHECKPOINTS:
            subset = all_windows[all_windows.groupby("gap_id").cumcount() < checkpoint]
            # A gap is eligible only if it has at least 'checkpoint' rows.
            counts_per_gap = all_windows.groupby("gap_id").size()
            eligible_ids = set(counts_per_gap[counts_per_gap >= checkpoint].index)
            subset = subset[subset["gap_id"].isin(eligible_ids)]
            actions = subset["action"].astype(str).str.upper()
            counts = Counter(actions)
            n_gaps = len(eligible_ids)
            n_obs = len(subset)
            directional = counts["BUY"] + counts["SELL"]
            m1_rows.append({
                "partition": partition, "checkpoint": checkpoint,
                "window_definition": f"cumulative_positions_1_to_{checkpoint}",
                "n_gaps": n_gaps, "n_observations": n_obs,
                "buy": counts["BUY"], "sell": counts["SELL"],
                "directional": directional,
                "directional_pct": safe_pct(directional, n_obs, n_gaps, directional),
            })

        if not all_windows.empty:
            m2_frames.append(all_windows.assign(partition=partition))
            m3_frames.append(all_windows.assign(partition=partition))
            actions = all_windows["action"].astype(str).str.upper()
            counts = Counter(actions)
            n_gaps = all_windows["gap_id"].nunique()
            n_obs = len(all_windows)
            directional = counts["BUY"] + counts["SELL"]
            m4_rows.append({
                "partition": partition, "n_gaps": n_gaps,
                "n_observations": n_obs, "buy": counts["BUY"],
                "sell": counts["SELL"], "hold": counts["HOLD"],
                "directional": directional,
                "buy_pct": safe_pct(counts["BUY"], n_obs, n_gaps, directional),
                "sell_pct": safe_pct(counts["SELL"], n_obs, n_gaps, directional),
                "hold_pct": safe_pct(counts["HOLD"], n_obs, n_gaps, directional),
                "directional_pct": safe_pct(directional, n_obs, n_gaps, directional),
            })

    combined_m2 = pd.concat(m2_frames, ignore_index=True) if m2_frames else pd.DataFrame()
    combined_m3 = pd.concat(m3_frames, ignore_index=True) if m3_frames else pd.DataFrame()
    m2 = summarize_actions(combined_m2, ["partition", "classification"]) if not combined_m2.empty else pd.DataFrame()
    m3 = summarize_actions(combined_m3, ["partition", "duration_class"]) if not combined_m3.empty else pd.DataFrame()

    m5_rows = []
    for partition in PARTITIONS:
        frame = signal_frames[partition]
        actions = frame["action"].astype(str).str.upper()
        counts = Counter(actions)
        n_obs = len(frame)
        n_gaps = int((gap_windows["partition"] == partition).sum())
        directional = counts["BUY"] + counts["SELL"]
        m5_rows.append({
            "partition": partition, "n_evaluable_rows": n_obs,
            "n_fully_contained_interruptions": n_gaps,
            "buy": counts["BUY"], "sell": counts["SELL"],
            "hold": counts["HOLD"], "directional": directional,
            "buy_pct_of_evaluable_rows": safe_pct(counts["BUY"], n_obs, n_gaps, directional),
            "sell_pct_of_evaluable_rows": safe_pct(counts["SELL"], n_obs, n_gaps, directional),
            "directional_pct_of_evaluable_rows": safe_pct(directional, n_obs, n_gaps, directional),
        })

    return {
        "M1_checkpoint_counts.csv": pd.DataFrame(m1_rows),
        "M2_by_gap_class.csv": m2,
        "M3_by_duration_class.csv": m3,
        "M4_post_gap_action_distribution.csv": pd.DataFrame(m4_rows),
        "M5_partition_signal_frequency.csv": pd.DataFrame(m5_rows),
    }


def write_results(out_dir: Path, frames: dict[str, pd.DataFrame],
                  metadata: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=False)
    for filename, frame in frames.items():
        frame.to_csv(out_dir / filename, index=False, encoding="utf-8")
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    checks = [
        "M1–M4 use only fully-contained Training and Validation interruptions.",
        "M1 checkpoints are cumulative windows: positions 1..k for k in 1, 3, 6, 12.",
        "M2 and M3 include all available observations up to 12, including the one 7-row partial window.",
        "A gap interrupted during SMA warm-up contributes zero post-gap observations, not HOLD.",
        "No post-gap window crosses an S1 segment boundary.",
        "M5 uses all evaluable Training and Validation rows; OOS is excluded.",
        "No fills, returns, execution costs, or profitability are calculated.",
        "Percentages are suppressed unless n_gaps >= 5 and directional signals >= 20.",
        "All source files are read-only; output is written to a new directory.",
    ]
    (out_dir / "checks.txt").write_text("\n".join(checks) + "\n", encoding="utf-8")
    manifest_lines = []
    for path in sorted(out_dir.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            manifest_lines.append(f"{sha256_file(path)}  {path.name}")
    (out_dir / "SHA256SUMS.txt").write_text(
        "\n".join(manifest_lines) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--training", required=True, type=Path)
    parser.add_argument("--validation", required=True, type=Path)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    for path in (args.training, args.validation, args.inventory):
        if not path.is_file():
            raise FileNotFoundError(path)
    if args.out.exists():
        raise FileExistsError(
            f"Output directory already exists; refusing to overwrite: {args.out}"
        )

    train = pd.read_csv(args.training, dtype={"segment": str})
    validation = pd.read_csv(args.validation, dtype={"segment": str})
    inventory = pd.read_csv(args.inventory, dtype=str).fillna("")
    validate_inputs(train, validation, inventory)

    signals = {"training": train, "validation": validation}
    gap_windows, windows = build_gap_windows(signals, inventory)

    # Fail closed if observed coverage differs from the audited counts.
    expected_coverage = {
        "training": {"MAPPED": 206, "INTERRUPTED_DURING_WARMUP": 30},
        "validation": {"MAPPED": 86},
    }
    for partition, expected in expected_coverage.items():
        observed = gap_windows[gap_windows["partition"] == partition][
            "mapping_status"
        ].value_counts().to_dict()
        if observed != expected:
            raise ValueError(
                f"{partition}: mapping coverage changed. "
                f"Expected {expected}, observed {observed}"
            )

    training_mapped = gap_windows[
        (gap_windows["partition"] == "training") &
        (gap_windows["mapping_status"] == "MAPPED")
    ]
    coverage_counts = training_mapped["available_observations"].value_counts().to_dict()
    if coverage_counts != {12: 205, 7: 1}:
        raise ValueError(f"Training post-gap coverage changed: {coverage_counts}")

    validation_mapped = gap_windows[
        (gap_windows["partition"] == "validation") &
        (gap_windows["mapping_status"] == "MAPPED")
    ]
    validation_counts = validation_mapped["available_observations"].value_counts().to_dict()
    if validation_counts != {12: 86}:
        raise ValueError(f"Validation post-gap coverage changed: {validation_counts}")

    frames = {
        "gap_window_coverage.csv": gap_windows,
        **build_measurements(gap_windows, windows, signals),
    }
    metadata = {
        "research_scope": "S1-A M1-M5 offline sensitivity measurements",
        "generated_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "inputs": {
            "training": {"path": str(args.training.resolve()),
                         "sha256": sha256_file(args.training)},
            "validation": {"path": str(args.validation.resolve()),
                           "sha256": sha256_file(args.validation)},
            "inventory": {"path": str(args.inventory.resolve()),
                          "sha256": sha256_file(args.inventory)},
        },
        "runtime": {
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "platform": platform.platform(),
        },
        "rules": {
            "sma_warmup_seconds": 9000,
            "post_gap_window_max_rows": 12,
            "m1_cumulative_checkpoints": list(CHECKPOINTS),
            "m2_m3_partial_windows_included": True,
            "oos_included": False,
            "percentage_minimum_gaps": 5,
            "percentage_minimum_directional_signals": 20,
        },
        "coverage": {
            "training": {
                "mapped_12": 205, "mapped_7": 1,
                "interrupted_during_warmup": 30,
            },
            "validation": {"mapped_12": 86},
        },
        "interpretation": (
            "Counts and signal frequencies only. No execution simulation, "
            "fills, returns, costs, or profitability conclusions."
        ),
    }
    write_results(args.out, frames, metadata)
    print(f"Created: {args.out}")
    for filename, frame in frames.items():
        print(f"{filename}: {len(frame)} rows")
    print(f"Manifest: {args.out / 'SHA256SUMS.txt'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
