"""P1 Deterministic USD High-Impact Macro News Blackout Guard for XAUUSD.

Blocks new entries within ±[before_min, after_min] of scheduled high-impact USD releases
(NFP, CPI, FOMC, Core PCE) using strictly schema-validated UTC timestamps — zero raw RSS
scraping and zero LLM prompt-injection surface. Protective SL/TP and emergency exits are
never blocked by this guard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_CALENDAR_PATH = Path(__file__).resolve().parents[1] / "data" / "usd_high_impact_calendar.json"
DEFAULT_BLACKOUT_BEFORE_MIN = 20
DEFAULT_BLACKOUT_AFTER_MIN = 20


@dataclass(frozen=True)
class MacroNewsEvent:
    event_id: str
    title: str
    currency: str
    impact: str
    timestamp_utc: datetime

    def to_dict(self, now_utc: datetime) -> dict[str, Any]:
        delta_min = round((self.timestamp_utc - now_utc).total_seconds() / 60.0, 1)
        return {
            "id": self.event_id,
            "title": self.title,
            "currency": self.currency,
            "impact": self.impact,
            "timestamp_utc": self.timestamp_utc.isoformat(),
            "minutes_from_now": delta_min,
        }


@dataclass(frozen=True)
class NewsBlackoutStatus:
    enabled: bool
    is_blocked: bool
    before_minutes: int
    after_minutes: int
    active_event: MacroNewsEvent | None
    next_event: MacroNewsEvent | None
    reason: str | None
    now_utc: datetime

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "is_blocked": self.is_blocked,
            "before_minutes": self.before_minutes,
            "after_minutes": self.after_minutes,
            "active_event": self.active_event.to_dict(self.now_utc) if self.active_event else None,
            "next_event": self.next_event.to_dict(self.now_utc) if self.next_event else None,
            "reason": self.reason,
        }


def is_news_blackout_enabled() -> bool:
    return os.getenv("NEWS_BLACKOUT_ENABLED", "true").strip().lower() != "false"


def _int_env(name: str, default: int, *, lo: int = 0, hi: int = 120) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        val = int(raw.strip())
        return max(lo, min(hi, val))
    except ValueError:
        return default


def load_high_impact_usd_events(calendar_path: Path | None = None) -> list[MacroNewsEvent]:
    """Load strictly validated HIGH-impact USD events from local JSON calendar."""
    env_override = os.getenv("USD_NEWS_CALENDAR_PATH", "").strip()
    path = calendar_path or (Path(env_override) if env_override else DEFAULT_CALENDAR_PATH)
    if not path.is_file():
        logger.warning("USD news calendar file not found at %s", path)
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed reading USD news calendar %s: %s", path, exc)
        return []

    out: list[MacroNewsEvent] = []
    for item in raw.get("events") or []:
        if not isinstance(item, dict):
            continue
        currency = str(item.get("currency", "")).upper().strip()
        impact = str(item.get("impact", "")).upper().strip()
        ts_raw = str(item.get("timestamp_utc", "")).strip()
        title = str(item.get("title", "")).strip()
        eid = str(item.get("id", "")).strip() or title
        if currency != "USD" or impact != "HIGH" or not ts_raw or not title:
            continue
        try:
            dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                continue
            dt_utc = dt.astimezone(timezone.utc)
        except ValueError:
            continue
        out.append(
            MacroNewsEvent(
                event_id=eid,
                title=title,
                currency=currency,
                impact=impact,
                timestamp_utc=dt_utc,
            )
        )
    out.sort(key=lambda e: e.timestamp_utc)
    return out


def check_news_blackout(
    now_utc: datetime,
    *,
    events: list[MacroNewsEvent] | None = None,
    before_minutes: int | None = None,
    after_minutes: int | None = None,
    enabled: bool | None = None,
) -> NewsBlackoutStatus:
    """Evaluate whether `now_utc` falls inside any high-impact USD news blackout window."""
    is_on = is_news_blackout_enabled() if enabled is None else enabled
    before_m = _int_env("NEWS_BLACKOUT_BEFORE_MIN", DEFAULT_BLACKOUT_BEFORE_MIN) if before_minutes is None else before_minutes
    after_m = _int_env("NEWS_BLACKOUT_AFTER_MIN", DEFAULT_BLACKOUT_AFTER_MIN) if after_minutes is None else after_minutes
    ev_list = load_high_impact_usd_events() if events is None else events

    active: MacroNewsEvent | None = None
    upcoming: MacroNewsEvent | None = None

    for ev in ev_list:
        win_start = ev.timestamp_utc - timedelta(minutes=before_m)
        win_end = ev.timestamp_utc + timedelta(minutes=after_m)
        if is_on and win_start <= now_utc <= win_end:
            active = ev
            break
        if ev.timestamp_utc >= now_utc and upcoming is None:
            upcoming = ev

    if active is not None:
        reason = (
            f"USD High-Impact News Blackout active: {active.title} "
            f"({active.timestamp_utc.strftime('%Y-%m-%d %H:%M')} UTC, -{before_m}m/+{after_m}m window)."
        )
        return NewsBlackoutStatus(
            enabled=is_on,
            is_blocked=True,
            before_minutes=before_m,
            after_minutes=after_m,
            active_event=active,
            next_event=active,
            reason=reason,
            now_utc=now_utc,
        )

    return NewsBlackoutStatus(
        enabled=is_on,
        is_blocked=False,
        before_minutes=before_m,
        after_minutes=after_m,
        active_event=None,
        next_event=upcoming,
        reason=None,
        now_utc=now_utc,
    )
