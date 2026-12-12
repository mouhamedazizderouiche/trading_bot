"""P0 Persistent Cross-Session Daily Account Loss Cap & Lock Service.

Enforces:
- Strict account identity scoped by (mt5_account.login, mt5_account.server) -> mt5_account_id.
- Cross-session realized P&L reconciliation from broker_deals (profit + commission + swap + fee).
- Live floating P&L (profit + swap) from fresh account-matched MT5 snapshot.
- Explicit DST-aware daily accounting boundary via ZoneInfo (default UTC).
- Persistent PostgreSQL daily lock (row-locked via FOR UPDATE) that survives all restarts
  and is NEVER silently reset on the same trading day.
- Fail-closed behavior whenever account identity is missing or P&L cannot be reconciled.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import logging
import os
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.execution.models.v1_models import (
    AccountDailyRiskStateRecord,
    BrokerDealRecord,
    MT5AccountRecord,
)
from app.domains.market_data.models.mt5_account_snapshot import MT5AccountSnapshotRecord

logger = logging.getLogger(__name__)

DEFAULT_DAILY_LOSS_LIMIT_USD = Decimal("100.00")
DEFAULT_DAILY_RESET_TZ = "UTC"
SNAPSHOT_MAX_AGE_SECONDS = 60


class DailyRiskError(ValueError):
    """Raised when account identity is invalid or daily risk cannot be safely evaluated."""


@dataclass(frozen=True)
class DailyAccountingWindow:
    trading_day: date
    reset_timezone: str
    window_start_utc: datetime
    next_reset_utc: datetime


@dataclass(frozen=True)
class DailyRiskEvaluation:
    mt5_account_id: int
    mt5_login: int
    mt5_server: str
    trading_day: date
    reset_timezone: str
    window_start_utc: datetime
    next_reset_utc: datetime
    currency: str
    daily_loss_limit: Decimal
    realized_net_pnl: Decimal
    floating_pnl: Decimal
    total_net_pnl: Decimal
    remaining_allowance: Decimal
    is_locked: bool
    lock_reason: str | None
    locked_at: datetime | None
    reconciliation_ok: bool
    reconciliation_error: str | None = None

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "mt5_account_id": self.mt5_account_id,
            "mt5_login": self.mt5_login,
            "mt5_server": self.mt5_server,
            "trading_day": self.trading_day.isoformat(),
            "reset_timezone": self.reset_timezone,
            "window_start_utc": self.window_start_utc.isoformat(),
            "next_reset_utc": self.next_reset_utc.isoformat(),
            "currency": self.currency,
            "daily_loss_limit": round(float(self.daily_loss_limit), 2),
            "realized_pnl": round(float(self.realized_net_pnl), 2),
            "floating_pnl": round(float(self.floating_pnl), 2),
            "total_net_pnl": round(float(self.total_net_pnl), 2),
            "remaining_allowance": round(float(self.remaining_allowance), 2),
            "is_locked": self.is_locked,
            "lock_reason": self.lock_reason,
            "locked_at": self.locked_at.isoformat() if self.locked_at else None,
            "reconciliation_ok": self.reconciliation_ok,
            "reconciliation_error": self.reconciliation_error,
        }


def _to_dec(val: Any, default: str = "0") -> Decimal:
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else Decimal(default)
    except Exception:
        return Decimal(default)


def get_configured_daily_loss_limit() -> Decimal:
    raw = os.getenv("DAILY_ACCOUNT_MAX_LOSS_USD", str(DEFAULT_DAILY_LOSS_LIMIT_USD)).strip()
    val = _to_dec(raw, str(DEFAULT_DAILY_LOSS_LIMIT_USD))
    if val <= Decimal("0"):
        raise DailyRiskError(f"DAILY_ACCOUNT_MAX_LOSS_USD must be positive, got {raw!r}.")
    return val


def get_configured_daily_reset_tz() -> str:
    tz_name = os.getenv("DAILY_RISK_RESET_TZ", DEFAULT_DAILY_RESET_TZ).strip() or DEFAULT_DAILY_RESET_TZ
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise DailyRiskError(f"Invalid DAILY_RISK_RESET_TZ: {tz_name!r}.") from exc
    return tz_name


def compute_daily_accounting_window(
    now_utc: datetime,
    tz_name: str | None = None,
) -> DailyAccountingWindow:
    """Compute DST-safe daily accounting window [local 00:00, next local 00:00) in UTC.

    On DST spring-forward days the window spans 23h; on fall-back days it spans 25h.
    Always converts via ZoneInfo so boundaries are unambiguous and never shift silently.
    """
    if now_utc.tzinfo is None:
        raise DailyRiskError("now_utc must be timezone-aware UTC.")
    resolved_tz = tz_name or get_configured_daily_reset_tz()
    try:
        tz = ZoneInfo(resolved_tz)
    except ZoneInfoNotFoundError as exc:
        raise DailyRiskError(f"Invalid reset timezone: {resolved_tz!r}.") from exc

    local_now = now_utc.astimezone(tz)
    t_day = local_now.date()
    start_local = datetime.combine(t_day, time(0, 0), tzinfo=tz)
    next_local = datetime.combine(t_day + timedelta(days=1), time(0, 0), tzinfo=tz)
    return DailyAccountingWindow(
        trading_day=t_day,
        reset_timezone=resolved_tz,
        window_start_utc=start_local.astimezone(timezone.utc),
        next_reset_utc=next_local.astimezone(timezone.utc),
    )


def validate_account_identity(acct: MT5AccountRecord | None) -> tuple[int, int, str]:
    """Fail closed if MT5 account identity (id, login, server) is missing or malformed."""
    if acct is None:
        raise DailyRiskError("MT5 account identity is missing; refusing operation (fail closed).")
    acct_id = getattr(acct, "id", None)
    login = getattr(acct, "login", None)
    server = str(getattr(acct, "server", "") or "").strip()
    if not isinstance(acct_id, int) or acct_id <= 0:
        raise DailyRiskError("MT5 account_id is missing or invalid.")
    if not isinstance(login, int) or login <= 0:
        raise DailyRiskError("MT5 account login is missing or invalid.")
    if not server:
        raise DailyRiskError("MT5 broker server is missing or empty.")
    return acct_id, login, server


async def evaluate_and_persist_daily_risk(
    db: AsyncSession,
    *,
    acct: MT5AccountRecord | None,
    snap: MT5AccountSnapshotRecord | None,
    now_utc: datetime,
    daily_loss_limit: Decimal | None = None,
    tz_name: str | None = None,
    persist: bool = True,
) -> DailyRiskEvaluation:
    """Reconcile cross-session daily P&L for one MT5 account, persist lock state, and fail closed on error.

    Concurrency: Uses row-level `SELECT ... FOR UPDATE` on `(mt5_account_id, trading_day)`.
    Lock latch: Once `is_locked=True` for `trading_day`, it is NEVER cleared on the same day.
    """
    acct_id, login, server = validate_account_identity(acct)
    currency = (getattr(acct, "currency", None) or "USD").upper()[:3]
    limit_amt = daily_loss_limit if daily_loss_limit is not None else get_configured_daily_loss_limit()
    if limit_amt <= Decimal("0"):
        raise DailyRiskError("daily_loss_limit must be positive.")

    win = compute_daily_accounting_window(now_utc, tz_name=tz_name)

    # Row-lock existing daily risk state for (mt5_account_id, trading_day)
    stmt = select(AccountDailyRiskStateRecord).where(
        AccountDailyRiskStateRecord.mt5_account_id == acct_id,
        AccountDailyRiskStateRecord.trading_day == win.trading_day,
    )
    if persist:
        stmt = stmt.with_for_update()
    state_row = (await db.execute(stmt)).scalar_one_or_none()

    # Check if yesterday was locked (explicit audit log on new trading day; NEVER mutates yesterday's row)
    if state_row is None and persist:
        prior_locked = (
            await db.execute(
                select(AccountDailyRiskStateRecord)
                .where(
                    AccountDailyRiskStateRecord.mt5_account_id == acct_id,
                    AccountDailyRiskStateRecord.trading_day < win.trading_day,
                    AccountDailyRiskStateRecord.is_locked.is_(True),
                )
                .order_by(desc(AccountDailyRiskStateRecord.trading_day))
                .limit(1)
            )
        ).scalar_one_or_none()
        if prior_locked is not None:
            logger.info(
                "Daily risk boundary crossed for account (%s@%s): prior locked day %s preserved; "
                "initializing new trading day %s (%s).",
                login,
                server,
                prior_locked.trading_day.isoformat(),
                win.trading_day.isoformat(),
                win.reset_timezone,
            )

        state_row = AccountDailyRiskStateRecord(
            mt5_account_id=acct_id,
            trading_day=win.trading_day,
            reset_timezone=win.reset_timezone,
            window_start_utc=win.window_start_utc,
            next_reset_utc=win.next_reset_utc,
            daily_loss_limit_amount=limit_amt,
            currency=currency,
            realized_net_pnl=Decimal("0"),
            floating_pnl=Decimal("0"),
            total_net_pnl=Decimal("0"),
            is_locked=False,
            lock_reason=None,
            locked_at=None,
            last_reconciled_at=now_utc,
        )
        db.add(state_row)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            state_row = (
                await db.execute(
                    select(AccountDailyRiskStateRecord)
                    .where(
                        AccountDailyRiskStateRecord.mt5_account_id == acct_id,
                        AccountDailyRiskStateRecord.trading_day == win.trading_day,
                    )
                    .with_for_update()
                )
            ).scalar_one()

    # Validate snapshot identity & freshness for floating P&L reconciliation
    reconciliation_ok = True
    reconciliation_error: str | None = None
    if snap is None:
        reconciliation_ok = False
        reconciliation_error = "MT5 account snapshot missing; cannot reconcile floating P&L (fail closed)."
    elif int(getattr(snap, "login", 0)) != login or str(getattr(snap, "server", "")).strip() != server:
        reconciliation_ok = False
        reconciliation_error = (
            f"MT5 snapshot identity mismatch ({getattr(snap, 'login', None)}@{getattr(snap, 'server', None)} "
            f"!= {login}@{server}); fail closed."
        )
    elif (now_utc - snap.reported_at) > timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS):
        reconciliation_ok = False
        reconciliation_error = (
            f"MT5 snapshot stale ({int((now_utc - snap.reported_at).total_seconds())}s > "
            f"{SNAPSHOT_MAX_AGE_SECONDS}s); fail closed."
        )

    # Reconcile cross-session realized P&L strictly from broker_deals for this mt5_account_id
    try:
        deals = (
            await db.execute(
                select(BrokerDealRecord).where(
                    BrokerDealRecord.mt5_account_id == acct_id,
                    BrokerDealRecord.broker_timestamp >= win.window_start_utc,
                    BrokerDealRecord.broker_timestamp < win.next_reset_utc,
                )
            )
        ).scalars().all()
        realized_net = sum(
            (
                _to_dec(d.profit) + _to_dec(d.commission) + _to_dec(d.swap) + _to_dec(d.fee)
                for d in deals
            ),
            Decimal("0"),
        )
    except Exception as exc:
        logger.exception("Broker deals reconciliation failed for account %s@%s", login, server)
        existing_locked = bool(state_row.is_locked) if state_row is not None else False
        existing_reason = state_row.lock_reason if state_row is not None else None
        existing_locked_at = state_row.locked_at if state_row is not None else None
        return DailyRiskEvaluation(
            mt5_account_id=acct_id,
            mt5_login=login,
            mt5_server=server,
            trading_day=win.trading_day,
            reset_timezone=win.reset_timezone,
            window_start_utc=win.window_start_utc,
            next_reset_utc=win.next_reset_utc,
            currency=currency,
            daily_loss_limit=limit_amt,
            realized_net_pnl=state_row.realized_net_pnl if state_row else Decimal("0"),
            floating_pnl=state_row.floating_pnl if state_row else Decimal("0"),
            total_net_pnl=state_row.total_net_pnl if state_row else Decimal("0"),
            remaining_allowance=Decimal("0"),
            is_locked=existing_locked,
            lock_reason=existing_reason or f"Reconciliation failure: {exc}",
            locked_at=existing_locked_at,
            reconciliation_ok=False,
            reconciliation_error=f"Broker deal query failed: {exc}",
        )

    floating_net = Decimal("0")
    if reconciliation_ok and snap is not None:
        floating_net = sum(
            (
                _to_dec(p.get("profit"), "0") + _to_dec(p.get("swap"), "0")
                for p in (snap.open_positions or [])
            ),
            Decimal("0"),
        )
    elif state_row is not None:
        # Preserve last known floating P&L when snapshot is unavailable
        floating_net = _to_dec(state_row.floating_pnl, "0")

    total_net = realized_net + floating_net
    was_locked = bool(state_row.is_locked) if state_row is not None else False
    is_locked = was_locked
    lock_reason = state_row.lock_reason if state_row is not None else None
    locked_at = state_row.locked_at if state_row is not None else None

    if not is_locked and total_net <= -limit_amt:
        is_locked = True
        locked_at = now_utc
        lock_reason = (
            f"Daily account loss limit reached ({total_net:.2f} <= -{limit_amt:.2f} {currency} "
            f"across all sessions on {win.trading_day.isoformat()} {win.reset_timezone})."
        )
        logger.warning(
            "DAILY ACCOUNT LOSS LOCK ENGAGED for %s@%s: %s",
            login,
            server,
            lock_reason,
        )

    remaining = max(Decimal("0"), limit_amt + total_net) if not is_locked else Decimal("0")

    if state_row is not None and persist:
        state_row.daily_loss_limit_amount = limit_amt
        state_row.currency = currency
        state_row.realized_net_pnl = realized_net
        state_row.floating_pnl = floating_net
        state_row.total_net_pnl = total_net
        state_row.is_locked = is_locked  # Monotonic latch within trading_day (never cleared)
        state_row.lock_reason = lock_reason
        state_row.locked_at = locked_at
        state_row.last_reconciled_at = now_utc
        state_row.updated_at = now_utc
        await db.flush()

    return DailyRiskEvaluation(
        mt5_account_id=acct_id,
        mt5_login=login,
        mt5_server=server,
        trading_day=win.trading_day,
        reset_timezone=win.reset_timezone,
        window_start_utc=win.window_start_utc,
        next_reset_utc=win.next_reset_utc,
        currency=currency,
        daily_loss_limit=limit_amt,
        realized_net_pnl=realized_net,
        floating_pnl=floating_net,
        total_net_pnl=total_net,
        remaining_allowance=remaining,
        is_locked=is_locked,
        lock_reason=lock_reason,
        locked_at=locked_at,
        reconciliation_ok=reconciliation_ok,
        reconciliation_error=reconciliation_error,
    )
