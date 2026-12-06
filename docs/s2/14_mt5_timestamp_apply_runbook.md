# MT5 UTC Timestamp Fix — Production/Dev Apply Runbook (`S2-BUG-TZ-001`)

**Branch:** `fix/mt5-utc-timestamps`  
**Migration:** `9b6d2f4a81c3 → d1a2b3c4e5f6` (`broker_epoch_raw`, `broker_server_tz`)  
**Default Broker Rule (`MetaQuotes-Demo`):** `MT5_SERVER_TZ=Europe/Nicosia`

---

## 1. Stop the MT5 Bridge
Stop any running `mt5_auto_bridge.py`, `mt5_candle_bridge.py`, or `mt5_quote_bridge.py` process so no new mis-labeled rows arrive during remediation:
```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "mt5_(auto|candle|quote)_bridge" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## 2. Take Fresh `pg_dump` Backup, Verify Hash & Scratch DB Restore-Check
```powershell
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$dump = "backups/pre_tz_fix_$ts.dump"
docker exec xau-postgres pg_dump -Fc -U trading -d trading -f /tmp/pre_tz_fix.dump
docker cp xau-postgres:/tmp/pre_tz_fix.dump $dump
(Get-FileHash $dump -Algorithm SHA256).Hash

# Mandatory restore-check into a scratch DB before touching live `trading`
docker exec xau-postgres psql -U trading -d postgres -c "DROP DATABASE IF EXISTS trading_restore_check;" -c "CREATE DATABASE trading_restore_check;"
docker exec xau-postgres pg_restore -U trading -d trading_restore_check --no-owner --no-privileges /tmp/pre_tz_fix.dump
docker exec xau-postgres psql -U trading -d trading -Atc "SELECT 'LIVE', (SELECT count(*) FROM market_candles), (SELECT count(*) FROM market_quotes);"
docker exec xau-postgres psql -U trading -d trading_restore_check -Atc "SELECT 'SCRATCH', (SELECT count(*) FROM market_candles), (SELECT count(*) FROM market_quotes);"
docker exec xau-postgres psql -U trading -d postgres -c "DROP DATABASE trading_restore_check;"
docker exec xau-postgres rm -f /tmp/pre_tz_fix.dump
```

## 3. Apply Reversible Alembic Schema Migration
```powershell
$env:DATABASE_URL="postgresql+asyncpg://trading:local_dev_only_please_change@127.0.0.1:5433/trading"
Push-Location backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current   # Must show: d1a2b3c4e5f6 (head)
Pop-Location
```

## 4. Dry-Run, Then Apply Idempotent Re-Backfill
```powershell
# 4a. Dry-run (read-only) — confirm unique_constraint_collisions == 0
.\.venv\Scripts\python.exe tools\mt5_bridge\rebackfill_mt5_timestamps.py --server-tz Europe/Nicosia

# 4b. Apply transactionally (writes reversible snapshot CSV under backups/)
.\.venv\Scripts\python.exe tools\mt5_bridge\rebackfill_mt5_timestamps.py `
  --server-tz Europe/Nicosia `
  --apply `
  --confirm-backup-path $dump

# 4c. Idempotence check — second run MUST report 0 candles & 0 quotes
.\.venv\Scripts\python.exe tools\mt5_bridge\rebackfill_mt5_timestamps.py --server-tz Europe/Nicosia
```

## 5. Start Bridge with `MT5_SERVER_TZ` Configured
```powershell
$env:MT5_SERVER_TZ="Europe/Nicosia"
.\.venv\Scripts\python.exe tools\mt5_bridge\mt5_auto_bridge.py
```

## 6. Post-Apply Verification Queries
```sql
-- 6a. Confirm zero unmigrated MT5 rows remain
SELECT count(*) AS unmigrated_candles FROM market_candles WHERE lower(source) LIKE '%mt5%' AND broker_epoch_raw IS NULL;
SELECT count(*) AS unmigrated_quotes  FROM market_quotes  WHERE lower(source) LIKE '%mt5%' AND broker_epoch_raw IS NULL;

-- 6b. Verify NEW live rows arriving after bridge restart carry non-null broker_epoch_raw & fresh UTC (<60s)
SELECT instrument, timestamp, broker_epoch_raw, broker_server_tz,
       EXTRACT(EPOCH FROM (NOW() - timestamp))::int AS age_sec
FROM market_quotes
WHERE broker_epoch_raw IS NOT NULL AND broker_server_tz = 'Europe/Nicosia'
ORDER BY timestamp DESC LIMIT 5;

-- 6c. Spot-check candle shift (server_epoch - utc_epoch must be 7200 winter or 10800 summer)
SELECT timeframe, timestamp, broker_epoch_raw,
       (broker_epoch_raw - EXTRACT(EPOCH FROM timestamp)::bigint) AS offset_sec
FROM market_candles WHERE broker_epoch_raw IS NOT NULL ORDER BY timestamp DESC LIMIT 10;

-- 6d. Anchor-bar spot-check after apply (verify known anchor bar e.g. 2026-11-27 18:04Z from raw 20:04 server)
SELECT id, timeframe, timestamp, broker_epoch_raw, broker_server_tz
FROM market_candles
WHERE timeframe = '1m' AND broker_epoch_raw = 1795809840;
-- Expected: timestamp = '2026-11-27 18:04:00+00', broker_server_tz = 'Europe/Nicosia'
```

## 7. Rollback Procedure (If Needed)
```powershell
# Option A: Restore exact original timestamps via snapshot CSV
.\.venv\Scripts\python.exe tools\mt5_bridge\rebackfill_mt5_timestamps.py --rollback --snapshot-csv backups/rebackfill_snapshot_<TS>.csv
# And optionally revert schema:
Push-Location backend; ..\.venv\Scripts\python.exe -m alembic downgrade -1; Pop-Location

# Option B: Full pg_restore from $dump
```
