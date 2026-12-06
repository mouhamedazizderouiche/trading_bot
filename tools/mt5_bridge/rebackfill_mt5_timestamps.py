"""M1 Step 5: Reversible MT5 Timestamp Re-Backfill Tool (DRY-RUN DEFAULT).

Reads PostgreSQL `market_candles` and `market_quotes` rows from MT5 sources and computes
(or applies, ONLY when --apply AND --confirm-backup-path are explicitly supplied) the
DST-aware `MT5_SERVER_TZ -> true UTC` correction, preserving the original raw broker epoch
in `broker_epoch_raw` and `broker_server_tz`.

Supports:
  --dry-run (default, 100% read-only)
  --apply --confirm-backup-path <dump_file> (exports reversible CSV snapshot + updates in transaction)
  --rollback --snapshot-csv <csv_file> (restores original timestamps verbatim)
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mt5_time import DEFAULT_MT5_SERVER_TZ, resolve_server_tz, server_epoch_ms_to_utc, server_epoch_to_utc


def _psql_query(container: str, user: str, db: str, sql: str) -> str:
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", user, "-d", db, "-At", "-F", "|", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _fetch_mt5_rows(container: str, user: str, db: str, only_unmigrated: bool = True) -> tuple[list[dict], list[dict]]:
    # Check if broker_epoch_raw column exists (may not exist yet on unmigrated DB during dry-run)
    col_check = _psql_query(
        container,
        user,
        db,
        "SELECT count(*) FROM information_schema.columns WHERE table_name='market_candles' AND column_name='broker_epoch_raw';",
    ).strip()
    has_raw_col = col_check == "1"
    unmig_clause = " AND broker_epoch_raw IS NULL" if (only_unmigrated and has_raw_col) else ""

    c_sql = (
        "SELECT id, instrument, timeframe, source, EXTRACT(EPOCH FROM timestamp)::bigint "
        "FROM market_candles "
        f"WHERE (lower(source) LIKE '%mt5%' OR lower(source) LIKE '%metaquotes%'){unmig_clause} "
        "ORDER BY id;"
    )
    q_sql = (
        "SELECT id, instrument, source, ROUND(EXTRACT(EPOCH FROM timestamp) * 1000)::bigint, COALESCE(sequence, 0) "
        "FROM market_quotes "
        f"WHERE (lower(source) LIKE '%mt5%' OR lower(source) LIKE '%metaquotes%'){unmig_clause} "
        "ORDER BY id;"
    )
    candles = []
    for line in _psql_query(container, user, db, c_sql).splitlines():
        if not line.strip():
            continue
        rid, inst, tf, src, ep = line.split("|")
        candles.append({"id": int(rid), "instrument": inst, "timeframe": tf, "source": src, "epoch_old": int(ep)})

    quotes = []
    for line in _psql_query(container, user, db, q_sql).splitlines():
        if not line.strip():
            continue
        rid, inst, src, ep, seq = line.split("|")
        quotes.append({"id": int(rid), "instrument": inst, "source": src, "epoch_old": int(ep), "sequence": int(seq)})

    return candles, quotes


def compute_dry_run_diff(candles: list[dict], quotes: list[dict], server_tz: str) -> dict:
    by_tf_shift: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    candle_samples = []
    candle_target_keys: set[tuple[str, str, str, int]] = set()
    candle_collisions = 0

    for c in candles:
        old_ep = c["epoch_old"]
        new_dt = server_epoch_to_utc(old_ep, server_tz)
        new_ep = int(new_dt.timestamp())
        shift_h = (new_ep - old_ep) // 3600
        by_tf_shift[f"{c['source']}:{c['timeframe']}"][f"{shift_h:+d}h"] += 1
        key = (c["instrument"], c["timeframe"], c["source"], new_ep)
        if key in candle_target_keys:
            candle_collisions += 1
        candle_target_keys.add(key)
        if len(candle_samples) < 5:
            candle_samples.append({
                "id": c["id"],
                "timeframe": c["timeframe"],
                "source": c["source"],
                "old_ts_mislabeled_utc": datetime.fromtimestamp(old_ep, tz=timezone.utc).isoformat(),
                "new_ts_true_utc": new_dt.isoformat(),
                "shift_hours": shift_h,
                "broker_epoch_raw": old_ep,
            })

    quote_shifts: dict[str, int] = defaultdict(int)
    quote_samples = []
    quote_target_keys: set[tuple[str, str, int]] = set()
    quote_collisions = 0
    for q in quotes:
        old_ms = q["epoch_old"]
        new_dt = server_epoch_ms_to_utc(old_ms, server_tz)
        new_ms = int(round(new_dt.timestamp() * 1000))
        shift_h = (new_ms - old_ms) // 3600000
        quote_shifts[f"{shift_h:+d}h"] += 1
        key = (q["instrument"], q["source"], new_ms)
        if key in quote_target_keys:
            quote_collisions += 1
        quote_target_keys.add(key)
        if len(quote_samples) < 5:
            quote_samples.append({
                "id": q["id"],
                "source": q["source"],
                "old_ts_mislabeled_utc": datetime.fromtimestamp(old_ms / 1000.0, tz=timezone.utc).isoformat(timespec="milliseconds"),
                "new_ts_true_utc": new_dt.isoformat(timespec="milliseconds"),
                "shift_hours": shift_h,
                "broker_epoch_raw": q["sequence"] if q["sequence"] > 0 else old_ms,
            })

    return {
        "mode": "DRY_RUN_ONLY (zero database writes)",
        "server_tz": server_tz,
        "market_candles": {
            "mt5_rows_to_shift": len(candles),
            "shift_breakdown_by_stream": {k: dict(v) for k, v in sorted(by_tf_shift.items())},
            "unique_constraint_collisions": candle_collisions,
            "sample_diffs": candle_samples,
        },
        "market_quotes": {
            "mt5_rows_to_shift": len(quotes),
            "shift_breakdown": dict(quote_shifts),
            "unique_constraint_collisions": quote_collisions,
            "sample_diffs": quote_samples,
        },
    }


def _exec_psql_script(container: str, user: str, db: str, sql: str) -> None:
    subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-v", "ON_ERROR_STOP=1", "-U", user, "-d", db],
        input=sql,
        text=True,
        capture_output=True,
        check=True,
    )


def _apply_updates(container: str, user: str, db: str, candles: list[dict], quotes: list[dict], tz: str) -> None:
    """Two-phase transactional update (avoids transient unique-key collisions)."""
    if not candles and not quotes:
        return
    stmts = ["BEGIN;"]
    # Phase 1: shift target rows far into past (-100 years) so no intermediate unique-key collision occurs
    if candles:
        c_ids = ",".join(str(c["id"]) for c in candles)
        stmts.append(f"UPDATE market_candles SET timestamp = timestamp - INTERVAL '100 years' WHERE id IN ({c_ids});")
        for c in candles:
            new_dt = server_epoch_to_utc(c["epoch_old"], tz)
            stmts.append(
                f"UPDATE market_candles SET timestamp = '{new_dt.isoformat()}'::timestamptz, "
                f"broker_epoch_raw = {c['epoch_old']}, broker_server_tz = '{tz}' WHERE id = {c['id']};"
            )
    if quotes:
        q_ids = ",".join(str(q["id"]) for q in quotes)
        stmts.append(f"UPDATE market_quotes SET timestamp = timestamp - INTERVAL '100 years' WHERE id IN ({q_ids});")
        for q in quotes:
            new_dt = server_epoch_ms_to_utc(q["epoch_old"], tz)
            raw_ep = q["sequence"] if q["sequence"] > 0 else q["epoch_old"]
            stmts.append(
                f"UPDATE market_quotes SET timestamp = '{new_dt.isoformat(timespec='milliseconds')}'::timestamptz, "
                f"broker_epoch_raw = {raw_ep}, broker_server_tz = '{tz}' WHERE id = {q['id']};"
            )
    stmts.append("COMMIT;")
    _exec_psql_script(container, user, db, "\n".join(stmts))


def _rollback_from_snapshot(container: str, user: str, db: str, snap_csv: Path) -> tuple[int, int]:
    c_rows, q_rows = [], []
    with snap_csv.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["table"] == "market_candles":
                c_rows.append((int(r["id"]), int(r["old_epoch"])))
            elif r["table"] == "market_quotes":
                q_rows.append((int(r["id"]), int(r["old_epoch"])))

    stmts = ["BEGIN;"]
    if c_rows:
        c_ids = ",".join(str(rid) for rid, _ in c_rows)
        stmts.append(f"UPDATE market_candles SET timestamp = timestamp - INTERVAL '100 years' WHERE id IN ({c_ids});")
        for rid, old_ep in c_rows:
            old_dt = datetime.fromtimestamp(old_ep, tz=timezone.utc)
            stmts.append(
                f"UPDATE market_candles SET timestamp = '{old_dt.isoformat()}'::timestamptz, "
                f"broker_epoch_raw = NULL, broker_server_tz = NULL WHERE id = {rid};"
            )
    if q_rows:
        q_ids = ",".join(str(rid) for rid, _ in q_rows)
        stmts.append(f"UPDATE market_quotes SET timestamp = timestamp - INTERVAL '100 years' WHERE id IN ({q_ids});")
        for rid, old_ms in q_rows:
            old_dt = datetime.fromtimestamp(old_ms / 1000.0, tz=timezone.utc)
            stmts.append(
                f"UPDATE market_quotes SET timestamp = '{old_dt.isoformat(timespec='milliseconds')}'::timestamptz, "
                f"broker_epoch_raw = NULL, broker_server_tz = NULL WHERE id = {rid};"
            )
    stmts.append("COMMIT;")
    _exec_psql_script(container, user, db, "\n".join(stmts))
    return len(c_rows), len(q_rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reversible MT5 UTC timestamp re-backfill tool.")
    parser.add_argument("--container", default="xau-postgres")
    parser.add_argument("--db-user", default="trading")
    parser.add_argument("--db-name", default="trading")
    parser.add_argument("--server-tz", default=DEFAULT_MT5_SERVER_TZ)
    parser.add_argument("--apply", action="store_true", help="Apply idempotent updates (requires --confirm-backup-path)")
    parser.add_argument("--confirm-backup-path", type=Path, default=None)
    parser.add_argument("--snapshot-out", type=Path, default=None)
    parser.add_argument("--rollback", action="store_true", help="Restore original timestamps from --snapshot-csv")
    parser.add_argument("--snapshot-csv", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.rollback:
        if args.snapshot_csv is None or not args.snapshot_csv.is_file():
            print("REFUSED: --rollback requires an existing --snapshot-csv file.", file=sys.stderr)
            return 2
        rc, rq = _rollback_from_snapshot(args.container, args.db_user, args.db_name, args.snapshot_csv)
        print(json.dumps({"mode": "ROLLBACK_COMPLETE", "candles_restored": rc, "quotes_restored": rq}, indent=2))
        return 0

    tz = resolve_server_tz(args.server_tz)
    candles, quotes = _fetch_mt5_rows(args.container, args.db_user, args.db_name, only_unmigrated=True)
    diff = compute_dry_run_diff(candles, quotes, tz)

    if not args.apply:
        print(json.dumps(diff, indent=2))
        return 0

    if args.confirm_backup_path is None or not args.confirm_backup_path.is_file():
        print("REFUSED: --apply requires an existing --confirm-backup-path pg_dump file.", file=sys.stderr)
        return 2
    if diff["market_candles"]["unique_constraint_collisions"] > 0 or diff["market_quotes"]["unique_constraint_collisions"] > 0:
        print("REFUSED: unique-constraint collision detected in dry-run.", file=sys.stderr)
        return 3

    snap_path = args.snapshot_out or (
        Path("backups") / f"rebackfill_snapshot_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.csv"
    )
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    with snap_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["table", "id", "old_epoch", "new_epoch"])
        for c in candles:
            new_ep = int(server_epoch_to_utc(c["epoch_old"], tz).timestamp())
            w.writerow(["market_candles", c["id"], c["epoch_old"], new_ep])
        for q in quotes:
            new_ms = int(round(server_epoch_ms_to_utc(q["epoch_old"], tz).timestamp() * 1000))
            w.writerow(["market_quotes", q["id"], q["epoch_old"], new_ms])

    _apply_updates(args.container, args.db_user, args.db_name, candles, quotes, tz)
    print(json.dumps({
        "mode": "APPLY_COMPLETE",
        "candles_updated": len(candles),
        "quotes_updated": len(quotes),
        "snapshot_csv": str(snap_path),
        "snapshot_sha256": hashlib.sha256(snap_path.read_bytes()).hexdigest(),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
