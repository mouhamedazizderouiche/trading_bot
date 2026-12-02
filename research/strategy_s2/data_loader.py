"""Immutable M5 dataset loader with SHA-256 verification, segment splitting, and OOS lock."""

from __future__ import annotations

import csv
import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from research.strategy_s2.types import Candle, PartitionName

DEFAULT_DATASET_PATH = Path(r"C:\xau-trading-data\XAUUSD_M5_raw.csv")
EXPECTED_DATASET_SHA256 = "2f5de132d11395b829d0622be4c1ac61589f0896bf6774b9c36e317c868172f3"
M5_STEP_SEC = 300

# Half-open UTC boundaries [start, end)
PARTITION_BOUNDS: dict[PartitionName, tuple[int, int]] = {
    "training": (
        int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc).timestamp()),
    ),
    "validation": (
        int(datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc).timestamp()),
    ),
    "out_of_sample": (
        int(datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc).timestamp()),
        int(datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc).timestamp()),
    ),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_scheduled_daily_rollover_gap(prev_epoch: int, next_epoch: int) -> bool:
    """Protocol v1.2 (Condition D2): Exact S1-A B2 scheduled daily rollover rule.

    Returns True ONLY when the gap duration is 3600..7500s (60-125 min) AND both
    the first missing M5 bucket (prev_epoch + 300) and the first post-gap candle
    (next_epoch) fall in the 22:00-01:00 UTC daily rollover window.
    Weekend boundaries (>40h) and all unplanned daytime/mid-session holes return False.
    """
    delta = next_epoch - prev_epoch
    if not (3600 <= delta <= 7500):
        return False
    start_tod = (prev_epoch + M5_STEP_SEC) % 86400
    end_tod = next_epoch % 86400
    in_window = lambda tod: (tod >= 22 * 3600 or tod <= 1 * 3600)
    return in_window(start_tod) and in_window(end_tod)


def is_calendar_known_close(epoch_sec: int, allowed_windows_utc: list[tuple[int, int]] | None = None) -> bool:
    """Amendment A3: Return True ONLY for calendar-known market boundaries (no foresight).

    Calendar-known closes:
    - Daily rollover start: 21:55 UTC bar (closes at 22:00 UTC)
    - Friday weekend close: Friday >= 20:55 UTC
    - Strategy session end: last bar before an allowed_utc_window end
    """
    dt = datetime.fromtimestamp(epoch_sec, tz=timezone.utc)
    minutes_of_day = dt.hour * 60 + dt.minute

    # Daily rollover at 22:00 UTC (21:55 M5 bar closes at 22:00)
    if minutes_of_day >= 21 * 60 + 55 or minutes_of_day < 1 * 60:
        return True

    # Friday weekend boundary (Friday = weekday 4, >= 20:55 UTC)
    if dt.weekday() == 4 and minutes_of_day >= 20 * 60 + 55:
        return True

    if allowed_windows_utc:
        in_any = any(start_m <= minutes_of_day < end_m for start_m, end_m in allowed_windows_utc)
        next_m = (minutes_of_day + 5) % (24 * 60)
        in_next = any(start_m <= next_m < end_m for start_m, end_m in allowed_windows_utc)
        if in_any and not in_next:
            return True

    return False


def split_into_segments(candles: list[Candle]) -> list[list[Candle]]:
    """Split chronological candles into contiguous 300-second segments."""
    if not candles:
        return []
    segments: list[list[Candle]] = [[candles[0]]]
    for prev, cur in zip(candles, candles[1:]):
        if cur.epoch_sec - prev.epoch_sec != M5_STEP_SEC:
            segments.append([cur])
        else:
            segments[-1].append(cur)
    return segments


def _guard_oos_access(
    *,
    partition: PartitionName | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    csv_path: Path | None = None,
    is_mode1_user: bool = False,
    allow_oos: bool = False,
) -> None:
    """Block ANY OOS access by partition name, date range, or file path (Condition C2 & A7)."""
    oos_start, oos_end = PARTITION_BOUNDS["out_of_sample"]
    touches_oos = partition == "out_of_sample"

    if csv_path is not None and "out_of_sample" in str(csv_path).lower():
        touches_oos = True

    if start_utc is not None or end_utc is not None:
        lo = int(start_utc.astimezone(timezone.utc).timestamp()) if start_utc else 0
        hi = int(end_utc.astimezone(timezone.utc).timestamp()) if end_utc else (oos_end + 1)
        if hi > oos_start and lo < oos_end:
            touches_oos = True

    if touches_oos:
        if is_mode1_user:
            raise PermissionError(
                "Amendment A7 violation: Mode 1 user strategies are strictly forbidden from accessing platform OOS."
            )
        if not allow_oos:
            raise PermissionError(
                "OOS partition is READ-ONLY locked. Explicit --allow-oos authorization is required after Validation review."
            )


def load_date_range_candles(
    start_utc: datetime,
    end_utc: datetime,
    *,
    csv_path: Path = DEFAULT_DATASET_PATH,
    expected_sha256: str = EXPECTED_DATASET_SHA256,
    is_mode1_user: bool = False,
    allow_oos: bool = False,
) -> list[Candle]:
    """Load candles in [start_utc, end_utc) with strict OOS date-range & path guards."""
    _guard_oos_access(
        start_utc=start_utc,
        end_utc=end_utc,
        csv_path=csv_path,
        is_mode1_user=is_mode1_user,
        allow_oos=allow_oos,
    )
    actual_hash = sha256_file(csv_path)
    if actual_hash != expected_sha256:
        raise ValueError(
            f"Dataset SHA-256 mismatch for {csv_path}: expected {expected_sha256}, got {actual_hash}"
        )
    lo = int(start_utc.astimezone(timezone.utc).timestamp())
    hi = int(end_utc.astimezone(timezone.utc).timestamp())
    candles: list[Candle] = []
    segment_id = 0
    prev_epoch: int | None = None
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            epoch = int(row["time_epoch"])
            if epoch < lo or epoch >= hi:
                continue
            if prev_epoch is not None:
                if epoch <= prev_epoch:
                    raise ValueError(f"Non-monotonic timestamp at epoch {epoch}")
                if epoch - prev_epoch != M5_STEP_SEC:
                    segment_id += 1
            candles.append(
                Candle(
                    epoch_sec=epoch,
                    timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
                    open=Decimal(row["open"]),
                    high=Decimal(row["high"]),
                    low=Decimal(row["low"]),
                    close=Decimal(row["close"]),
                    tick_volume=int(row["tick_volume"]),
                    segment_id=segment_id,
                )
            )
            prev_epoch = epoch
    return candles


def load_partition_candles(
    partition: PartitionName,
    *,
    csv_path: Path = DEFAULT_DATASET_PATH,
    expected_sha256: str = EXPECTED_DATASET_SHA256,
    is_mode1_user: bool = False,
    allow_oos: bool = False,
) -> list[Candle]:
    """Load candles for one partition with strict SHA-256 and OOS isolation guards."""
    _guard_oos_access(
        partition=partition,
        csv_path=csv_path,
        is_mode1_user=is_mode1_user,
        allow_oos=allow_oos,
    )

    actual_hash = sha256_file(csv_path)
    if actual_hash != expected_sha256:
        raise ValueError(
            f"Dataset SHA-256 mismatch for {csv_path}: expected {expected_sha256}, got {actual_hash}"
        )

    lo, hi = PARTITION_BOUNDS[partition]
    candles: list[Candle] = []
    segment_id = 0
    prev_epoch: int | None = None

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            epoch = int(row["time_epoch"])
            if epoch < lo or epoch >= hi:
                continue
            if prev_epoch is not None:
                if epoch <= prev_epoch:
                    raise ValueError(f"Non-monotonic timestamp at epoch {epoch}")
                if epoch - prev_epoch != M5_STEP_SEC:
                    segment_id += 1
            candles.append(
                Candle(
                    epoch_sec=epoch,
                    timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
                    open=Decimal(row["open"]),
                    high=Decimal(row["high"]),
                    low=Decimal(row["low"]),
                    close=Decimal(row["close"]),
                    tick_volume=int(row["tick_volume"]),
                    segment_id=segment_id,
                )
            )
            prev_epoch = epoch

    return candles
