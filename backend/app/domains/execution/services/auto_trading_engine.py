"""Mode 2 Autonomous Trading Session & Order Intent Execution Engine (Baseline v1.1).

Strictly enforces:
- MT5 broker account & broker_deals as source of truth (zero fake paper_trades)
- Budget >= 100 in account currency, immutable end_policy='close_all' for Mode 2
- Explicit client consent recorded with session
- Row-locked kill_flags checked in the same transaction as order_intent creation
- Stop-loss-based Decimal position sizing (position_sizer.py) floored to volume_step
- Real MT5 order execution via order_intents -> mt5_auto_bridge.py -> mt5.order_send
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import os
from typing import Any
import uuid

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.execution.models.v1_models import (
    BrokerDealRecord,
    IntentTransitionRecord,
    KillFlagRecord,
    MT5AccountRecord,
    OrderIntentRecord,
    RiskProfileRecord,
    SessionTransitionRecord,
    TradingSessionV1Record,
    WorkerHeartbeatRecord,
)
from app.domains.execution.services.daily_risk_guard import (
    DailyRiskError,
    DailyRiskEvaluation,
    evaluate_and_persist_daily_risk,
)
from app.domains.execution.services.news_blackout_guard import check_news_blackout
from app.domains.market_data.models.candle_record import MarketCandleRecord
from app.domains.market_data.models.mt5_account_snapshot import MT5AccountSnapshotRecord
from app.domains.market_data.models.quote_record import MarketQuoteRecord
from app.domains.risk.services.position_sizer import (
    InstrumentSpecification,
    RiskCalculationError,
    TradeSide,
    calculate_position_size,
)


logger = logging.getLogger(__name__)

RESERVING_STATES = (
    "SCHEDULED",
    "RUNNING",
    "CLOSING",
    "HALTED",
    "RECONCILING",
    "CLOSE_FAILED",
)
IN_FLIGHT_INTENT_STATUSES = ("INTENT_RECORDED", "SENDING", "ACCEPTED", "UNKNOWN")
CONSENT_TEXT_VERSION = "v1.1-demo-auto-mode2"
MAX_ENTRY_SPREAD_USD = Decimal("0.60")
MAX_FAST_SCALP_SPREAD_USD = Decimal("0.35")
ROLLOVER_BLOCKED_UTC_HOURS = (21, 22)
ACTIVE_TRADING_UTC_HOURS = tuple(range(7, 20))  # 07:00-19:59 UTC (London + NY active Gold liquidity)
STALE_IN_FLIGHT_SECONDS = 45
MAX_CLOSE_ATTEMPTS_PER_TICKET = 5
ENGINE_MAX_CONCURRENT_POSITIONS = 1
STRONG_TICK_DELTA_USD = Decimal("0.25")
PRE_ROLLOVER_FLAT_UTC = (20, 45)
INTRADAY_MAX_HOLD_MINUTES = 60
EST_COMMISSION_PER_OZ = Decimal("0.07")
DEFAULT_SPREAD_ALLOWANCE_USD = Decimal("0.20")
VALID_STRATEGY_MODES = ("adaptive_ai", "trend_3tf", "fast_scalp")


def evaluate_exit_design1(
    *,
    pos: dict[str, Any],
    now_utc: datetime,
    tick_size: Decimal,
    initial_stop_dist: Decimal | None = None,
    live_spread: Decimal | None = None,
) -> dict[str, Any]:
    """Exit Design 1: Pre-rollover flat (20:45 UTC), 60m stagnant time stop, and +1R Net-Breakeven.

    Uses frozen initial 1R when provided; accounts for spread + $0.07/oz commission on breakeven.
    """
    side_p = str(pos.get("side") or "BUY").upper()
    open_p = _to_dec(pos.get("price_open"), "0")
    curr_p = _to_dec(pos.get("price_current"), "0")
    sl_p = _to_dec(pos.get("sl"), "0")
    if open_p <= 0 or curr_p <= 0 or sl_p <= 0:
        return {"action": "HOLD"}

    # 1. Pre-rollover flat cutoff (20:45 UTC -> avoid 21:00 UTC rollover spread blowout & Friday close gap)
    if (now_utc.hour == PRE_ROLLOVER_FLAT_UTC[0] and now_utc.minute >= PRE_ROLLOVER_FLAT_UTC[1]) or (
        now_utc.hour in ROLLOVER_BLOCKED_UTC_HOURS
    ):
        return {
            "action": "CLOSE",
            "reason": f"Pre-rollover flat cutoff ({now_utc.strftime('%H:%M')} UTC >= 20:45 UTC).",
        }

    fav_move = (curr_p - open_p) if side_p == "BUY" else (open_p - curr_p)
    spread_cost = live_spread if (live_spread is not None and live_spread > Decimal("0")) else DEFAULT_SPREAD_ALLOWANCE_USD
    rt_cost = spread_cost + EST_COMMISSION_PER_OZ

    # Determine initial 1R (prefer frozen initial_stop_dist from open intent; fallback to losing-side SL)
    r_dist = initial_stop_dist if (initial_stop_dist is not None and initial_stop_dist > Decimal("0")) else Decimal("0")
    if r_dist <= Decimal("0"):
        if side_p == "BUY" and sl_p < open_p:
            r_dist = open_p - sl_p
        elif side_p == "SELL" and sl_p > open_p:
            r_dist = sl_p - open_p

    # Already protected at or past net breakeven?
    net_be_sl = _quantize_price(
        open_p + rt_cost if side_p == "BUY" else open_p - rt_cost,
        tick_size,
    )
    already_at_be = (sl_p >= net_be_sl) if side_p == "BUY" else (sl_p <= net_be_sl)

    # 2. Cost-aware Net-Breakeven move at +1.0R net (never before +1R)
    if r_dist > Decimal("0") and not already_at_be and fav_move >= (r_dist + rt_cost):
        improves = (net_be_sl > sl_p) if side_p == "BUY" else (net_be_sl < sl_p)
        if improves:
            return {
                "action": "MODIFY_SL",
                "new_sl": net_be_sl,
                "reason": (
                    f"Net +1R reached ({fav_move:+.2f} >= {r_dist + rt_cost:.2f} USD); "
                    f"moving SL to net breakeven {net_be_sl:.2f} (covers spread+comm {rt_cost:.2f})."
                ),
            }

    # 3. Per-trade time stop (60m = 12 M5 bars) for stagnant trades that have not reached +1R/BE
    t_raw = pos.get("time_utc")
    if t_raw and not already_at_be:
        try:
            opened_dt = datetime.fromisoformat(str(t_raw).replace("Z", "+00:00"))
            age_min = (now_utc - opened_dt).total_seconds() / 60.0
            if age_min >= INTRADAY_MAX_HOLD_MINUTES and (r_dist <= Decimal("0") or fav_move < r_dist):
                return {
                    "action": "CLOSE",
                    "reason": f"Per-trade time stop reached ({age_min:.0f}m >= {INTRADAY_MAX_HOLD_MINUTES}m without reaching +1R).",
                }
        except ValueError:
            pass

    return {"action": "HOLD"}


def is_fast_scalp_enabled() -> bool:
    """Feature flag: experimental fast_scalp is OFF by default."""
    return os.getenv("ENABLE_EXPERIMENTAL_FAST_SCALP", "false").strip().lower() == "true"


def is_demo_only_enforced() -> bool:
    """Demo-only safety interlock: real-money MT5 accounts are blocked by default."""
    return os.getenv("ALLOW_REAL_MT5_TRADING", "false").strip().lower() != "true"


def analyze_live_market_context(
    recent_quotes: list[MarketQuoteRecord] | None,
    candles_m1: list[MarketCandleRecord],
    candles_m5: list[MarketCandleRecord],
    bid: Decimal,
    ask: Decimal,
) -> dict[str, Any]:
    """Read real-time tick order-flow, M1 wick rejection, and M5 micro support/resistance."""
    tick_delta = Decimal("0")
    upticks = 0
    downticks = 0
    tick_bias = "NEUTRAL"
    if recent_quotes and len(recent_quotes) >= 4:
        mids = [(Decimal(q.bid) + Decimal(q.ask)) / Decimal("2") for q in recent_quotes]
        tick_delta = mids[-1] - mids[0]
        for i in range(1, len(mids)):
            if mids[i] > mids[i - 1]:
                upticks += 1
            elif mids[i] < mids[i - 1]:
                downticks += 1
        if tick_delta >= STRONG_TICK_DELTA_USD:
            tick_bias = "BUY"
        elif tick_delta <= -STRONG_TICK_DELTA_USD:
            tick_bias = "SELL"
        elif tick_delta >= Decimal("0.15") and upticks >= downticks:
            tick_bias = "BUY"
        elif tick_delta <= Decimal("-0.15") and downticks >= upticks:
            tick_bias = "SELL"

    upper_wick_ratio = Decimal("0")
    lower_wick_ratio = Decimal("0")
    if candles_m1:
        last_m1 = candles_m1[-1]
        h, l, o, c = Decimal(last_m1.high), Decimal(last_m1.low), Decimal(last_m1.open), Decimal(last_m1.close)
        rng = h - l
        if rng > Decimal("0"):
            upper_wick_ratio = (h - max(o, c)) / rng
            lower_wick_ratio = (min(o, c) - l) / rng

    m5_window = candles_m5[-20:] if len(candles_m5) >= 20 else candles_m5
    local_res = max((Decimal(b.high) for b in m5_window), default=Decimal("0"))
    local_sup = min((Decimal(b.low) for b in m5_window), default=Decimal("0"))

    return {
        "tick_bias": tick_bias,
        "tick_delta": tick_delta,
        "upticks": upticks,
        "downticks": downticks,
        "upper_wick_ratio": upper_wick_ratio,
        "lower_wick_ratio": lower_wick_ratio,
        "local_res": local_res,
        "local_sup": local_sup,
        "spread": ask - bid,
    }


def check_spike_exhaustion(
    candles: list[MarketCandleRecord],
    atr_val: Decimal,
    live_mid: Decimal,
) -> str | None:
    """Detect single-bar spikes, live forming-bar spikes, and consecutive abnormal candles."""
    if not candles or atr_val <= Decimal("0"):
        return None
    last = candles[-1]
    body = abs(Decimal(last.close) - Decimal(last.open))
    rng = Decimal(last.high) - Decimal(last.low)
    if body > atr_val * Decimal("1.8") or rng > atr_val * Decimal("2.5"):
        return f"Vertical spike guard active (body {body:.2f}, range {rng:.2f} vs ATR {atr_val:.2f})."

    forming_move = abs(live_mid - Decimal(last.close))
    if forming_move > atr_val * Decimal("1.2"):
        return f"Forming-bar spike guard active (live move {forming_move:.2f} > 1.2x ATR {atr_val * Decimal('1.2'):.2f})."

    if len(candles) >= 2:
        prev = candles[-2]
        prev_body = abs(Decimal(prev.close) - Decimal(prev.open))
        two_bar_span = max(Decimal(last.high), Decimal(prev.high)) - min(Decimal(last.low), Decimal(prev.low))
        if (body > atr_val * Decimal("1.2") and prev_body > atr_val * Decimal("1.2")) or (
            two_bar_span > atr_val * Decimal("3.2")
        ):
            return (
                f"Consecutive spike guard active (2-bar span {two_bar_span:.2f}, "
                f"bodies {prev_body:.2f}/{body:.2f} vs ATR {atr_val:.2f})."
            )
    return None


def _evaluate_fast_scalp_signal(
    candles_m1: list[MarketCandleRecord],
    candles_m5: list[MarketCandleRecord],
    bid: Decimal,
    ask: Decimal,
    tick_size: Decimal,
    recent_quotes: list[MarketQuoteRecord] | None = None,
) -> dict[str, Any]:
    """Fast dynamic profit-lock scalper on M1/M5 + live tick flow, wick rejection, and M5 S/R."""
    spread = ask - bid
    if spread > MAX_FAST_SCALP_SPREAD_USD:
        return {
            "action": "HOLD",
            "reason": f"Fast Scalp spread guard active ({spread:.2f} > {MAX_FAST_SCALP_SPREAD_USD:.2f} USD).",
        }
    if len(candles_m1) < 20 or len(candles_m5) < 25:
        return {"action": "HOLD", "reason": "Waiting for sufficient completed M1/M5 MT5 candles."}

    closes_m1 = [Decimal(c.close) for c in candles_m1]
    closes_m5 = [Decimal(c.close) for c in candles_m5]
    ema5_m1 = _ema(closes_m1, 5)
    ema13_m1 = _ema(closes_m1, 13)
    ema9_m5 = _ema(closes_m5, 9)
    ema21_m5 = _ema(closes_m5, 21)
    atr_m1 = _atr(candles_m1, 14)
    rsi_m1 = _rsi(closes_m1, 14)
    rsi_m5 = _rsi(closes_m5, 14)

    if not ema5_m1 or not ema13_m1 or not ema9_m5 or not ema21_m5 or atr_m1 is None or atr_m1 <= 0:
        return {"action": "HOLD", "reason": "Fast Scalp indicators warming up."}

    ctx = analyze_live_market_context(recent_quotes, candles_m1, candles_m5, bid, ask)

    # Dead-market / spread-to-volatility quality filter
    if atr_m1 < Decimal("0.35") or spread > atr_m1 * Decimal("0.45"):
        return {
            "action": "HOLD",
            "reason": f"Low-quality volatility/spread ratio (M1 ATR {atr_m1:.2f}, spread {spread:.2f}); waiting for clean liquidity.",
        }

    m1_last = candles_m1[-1]
    m1_close = Decimal(m1_last.close)
    m1_open = Decimal(m1_last.open)
    m1_high = Decimal(m1_last.high)
    m1_low = Decimal(m1_last.low)
    f1, s1 = ema5_m1[-1], ema13_m1[-1]
    f5, s5 = ema9_m5[-1], ema21_m5[-1]

    # Spike exhaustion guard: completed bar, live forming bar, and consecutive abnormal candles
    live_mid = (bid + ask) / Decimal("2")
    spike_block = check_spike_exhaustion(candles_m1, atr_m1, live_mid)
    if spike_block is not None:
        return {"action": "HOLD", "reason": spike_block}

    # Avoid entering on an already-exhausted M1 spike
    if abs(m1_close - s1) > max(atr_m1 * Decimal("1.5"), Decimal("1.50")):
        return {
            "action": "HOLD",
            "reason": f"M1 burst overextended ({abs(m1_close - s1):.2f} from EMA13); waiting for tight entry.",
        }

    # Strict 2:1 Reward:Risk geometry — SL [$1.50, $1.80], TP = 2.0 * SL ($3.00-$3.60)
    stop_dist = max(atr_m1, Decimal("1.50"))
    stop_dist = min(stop_dist, Decimal("1.80"))
    tp_dist = stop_dist * Decimal("2.0")
    flow_txt = f"Flow {ctx['tick_bias']} ({ctx['tick_delta']:+.2f})"

    # Higher-timeframe alignment enforced: M1 can NEVER override M5 direction
    if f5 > s5 and f1 > s1 and m1_close > m1_open:
        if rsi_m1 is not None and rsi_m1 > Decimal("66"):
            return {
                "action": "HOLD",
                "reason": f"Overbought top filter active (M1 RSI {rsi_m1:.1f}; {flow_txt}); skipping late BUY.",
            }
        if ctx["tick_bias"] == "SELL":
            return {
                "action": "HOLD",
                "reason": f"Live tick order-flow disagrees ({flow_txt}); blocking BUY into live drop.",
            }
        if ctx["upper_wick_ratio"] > Decimal("0.55"):
            return {
                "action": "HOLD",
                "reason": f"Bearish upper-wick rejection ({ctx['upper_wick_ratio']*100:.0f}% wick); blocking BUY.",
            }
        if ctx["local_res"] > 0 and Decimal("0") < (ctx["local_res"] - ask) <= Decimal("0.60"):
            return {
                "action": "HOLD",
                "reason": f"Overhead M5 resistance at {ctx['local_res']:.2f} (ask {ask:.2f}); waiting for breakout.",
            }
        entry = ask
        sl = _quantize_price(entry - stop_dist, tick_size)
        tp = _quantize_price(entry + tp_dist, tick_size)
        return {
            "action": "BUY",
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "stop_distance": entry - sl,
            "atr_m5": atr_m1,
            "reason": f"Fast Scalp M5+M1 Aligned BUY: {flow_txt}, RSI {rsi_m1:.1f}, ATR {atr_m1:.2f}.",
        }

    if f5 < s5 and f1 < s1 and m1_close < m1_open:
        if rsi_m1 is not None and rsi_m1 < Decimal("34"):
            return {
                "action": "HOLD",
                "reason": f"Oversold bottom filter active (M1 RSI {rsi_m1:.1f}; {flow_txt}); skipping late SELL.",
            }
        if ctx["tick_bias"] == "BUY":
            return {
                "action": "HOLD",
                "reason": f"Live tick order-flow disagrees ({flow_txt}); blocking SELL into live bounce.",
            }
        if ctx["lower_wick_ratio"] > Decimal("0.55"):
            return {
                "action": "HOLD",
                "reason": f"Bullish lower-wick absorption ({ctx['lower_wick_ratio']*100:.0f}% wick); blocking SELL.",
            }
        if ctx["local_sup"] > 0 and Decimal("0") < (bid - ctx["local_sup"]) <= Decimal("0.60"):
            return {
                "action": "HOLD",
                "reason": f"Floor M5 support at {ctx['local_sup']:.2f} (bid {bid:.2f}); blocking SELL into support.",
            }
        entry = bid
        sl = _quantize_price(entry + stop_dist, tick_size)
        tp = _quantize_price(entry - tp_dist, tick_size)
        return {
            "action": "SELL",
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "stop_distance": sl - entry,
            "atr_m5": atr_m1,
            "reason": f"Fast Scalp M5+M1 Aligned SELL: {flow_txt}, RSI {rsi_m1:.1f}, ATR {atr_m1:.2f}.",
        }

    return {
        "action": "HOLD",
        "reason": f"Scanning market ({flow_txt}; RSI {rsi_m1:.1f}; ATR {atr_m1:.2f}; S/R {ctx['local_sup']:.2f}-{ctx['local_res']:.2f}).",
    }


def _is_gold_symbol(symbol: str) -> bool:
    s = (symbol or "").strip().upper()
    return s.startswith("XAUUSD") or s.startswith("GOLD")


def check_market_entry_guards(
    now_utc: datetime,
    bid: Decimal,
    ask: Decimal,
    *,
    max_spread_usd: Decimal = MAX_ENTRY_SPREAD_USD,
) -> str | None:
    """Block new entries during illiquid rollover/Asian chop hours or abnormal spread spikes."""
    if now_utc.hour in ROLLOVER_BLOCKED_UTC_HOURS:
        return f"Rollover guard active ({now_utc.hour:02d}:00 UTC is within 21:00-23:00 UTC rollover window)."
    if now_utc.hour not in ACTIVE_TRADING_UTC_HOURS:
        return (
            f"Liquidity session guard active ({now_utc.hour:02d}:00 UTC is outside "
            "07:00-20:00 UTC London/NY active Gold session)."
        )
    if bid <= Decimal("0") or ask <= Decimal("0") or ask < bid:
        return f"Invalid quote received (bid={bid}, ask={ask})."
    spread = ask - bid
    if spread > max_spread_usd:
        return f"Spread guard active (live spread {spread:.2f} > max {max_spread_usd:.2f} USD)."
    return None


class SessionEngineError(ValueError):
    """Domain error raised on invalid session or execution operations."""


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _to_dec(val: Any, default: str = "0") -> Decimal:
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else Decimal(default)
    except Exception:
        return Decimal(default)


def _quantize_price(price: Decimal, tick_size: Decimal) -> Decimal:
    if tick_size <= Decimal("0"):
        return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    steps = (price / tick_size).to_integral_value(rounding=ROUND_HALF_UP)
    return steps * tick_size


def _ema(values: list[Decimal], period: int) -> list[Decimal]:
    if len(values) < period or period <= 0:
        return []
    k = Decimal("2") / Decimal(period + 1)
    ema_val = sum(values[:period], Decimal("0")) / Decimal(period)
    out = [ema_val]
    for v in values[period:]:
        ema_val = v * k + ema_val * (Decimal("1") - k)
        out.append(ema_val)
    return out


def _rsi(values: list[Decimal], period: int = 14) -> Decimal | None:
    """Wilder RSI(period) in Decimal to prevent buying overbought tops or selling oversold bottoms."""
    if len(values) < period + 1:
        return None
    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        gains.append(diff if diff > Decimal("0") else Decimal("0"))
        losses.append(-diff if diff < Decimal("0") else Decimal("0"))
    avg_g = sum(gains[:period], Decimal("0")) / Decimal(period)
    avg_l = sum(losses[:period], Decimal("0")) / Decimal(period)
    for i in range(period, len(gains)):
        avg_g = (avg_g * Decimal(period - 1) + gains[i]) / Decimal(period)
        avg_l = (avg_l * Decimal(period - 1) + losses[i]) / Decimal(period)
    if avg_l <= Decimal("0"):
        return Decimal("100")
    rs = avg_g / avg_l
    return Decimal("100") - (Decimal("100") / (Decimal("1") + rs))


def _atr(candles: list[MarketCandleRecord], period: int = 14) -> Decimal | None:
    if len(candles) < period + 1:
        return None
    trs: list[Decimal] = []
    for i in range(1, len(candles)):
        h = Decimal(candles[i].high)
        l = Decimal(candles[i].low)
        pc = Decimal(candles[i - 1].close)
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
    if len(trs) < period:
        return None
    atr_val = sum(trs[:period], Decimal("0")) / Decimal(period)
    for tr in trs[period:]:
        atr_val = (atr_val * Decimal(period - 1) + tr) / Decimal(period)
    return atr_val


def _adx(candles: list[MarketCandleRecord], period: int = 14) -> Decimal | None:
    """Wilder ADX(period) in Decimal for trend-strength gating."""
    if len(candles) < period * 2 + 1:
        return None
    trs: list[Decimal] = []
    plus_dms: list[Decimal] = []
    minus_dms: list[Decimal] = []
    for i in range(1, len(candles)):
        h = Decimal(candles[i].high)
        l = Decimal(candles[i].low)
        pc = Decimal(candles[i - 1].close)
        ph = Decimal(candles[i - 1].high)
        pl = Decimal(candles[i - 1].low)
        tr = max(h - l, abs(h - pc), abs(l - pc))
        up = h - ph
        dn = pl - l
        pdm = up if (up > dn and up > Decimal("0")) else Decimal("0")
        mdm = dn if (dn > up and dn > Decimal("0")) else Decimal("0")
        trs.append(tr)
        plus_dms.append(pdm)
        minus_dms.append(mdm)

    atr_s = sum(trs[:period], Decimal("0")) / Decimal(period)
    pdm_s = sum(plus_dms[:period], Decimal("0")) / Decimal(period)
    mdm_s = sum(minus_dms[:period], Decimal("0")) / Decimal(period)
    dxs: list[Decimal] = []
    for i in range(period, len(trs)):
        atr_s = (atr_s * Decimal(period - 1) + trs[i]) / Decimal(period)
        pdm_s = (pdm_s * Decimal(period - 1) + plus_dms[i]) / Decimal(period)
        mdm_s = (mdm_s * Decimal(period - 1) + minus_dms[i]) / Decimal(period)
        if atr_s <= Decimal("0"):
            dxs.append(Decimal("0"))
            continue
        pdi = Decimal("100") * pdm_s / atr_s
        mdi = Decimal("100") * mdm_s / atr_s
        sdi = pdi + mdi
        dx = (Decimal("100") * abs(pdi - mdi) / sdi) if sdi > Decimal("0") else Decimal("0")
        dxs.append(dx)

    if len(dxs) < period:
        return None
    adx_val = sum(dxs[:period], Decimal("0")) / Decimal(period)
    for dx in dxs[period:]:
        adx_val = (adx_val * Decimal(period - 1) + dx) / Decimal(period)
    return adx_val


async def _get_latest_snapshot(
    db: AsyncSession,
    *,
    login: int | None = None,
    server: str | None = None,
) -> MT5AccountSnapshotRecord | None:
    stmt = select(MT5AccountSnapshotRecord)
    if login is not None:
        stmt = stmt.where(MT5AccountSnapshotRecord.login == login)
    if server is not None:
        stmt = stmt.where(MT5AccountSnapshotRecord.server == server)
    stmt = stmt.order_by(desc(MT5AccountSnapshotRecord.reported_at)).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none()


async def _upsert_mt5_account_from_snapshot(
    db: AsyncSession, snap: MT5AccountSnapshotRecord
) -> MT5AccountRecord:
    stmt = select(MT5AccountRecord).where(
        MT5AccountRecord.login == snap.login,
        MT5AccountRecord.server == snap.server,
    )
    acct = (await db.execute(stmt)).scalar_one_or_none()
    margin_mode = snap.margin_mode.lower() if snap.margin_mode else "hedging"
    if margin_mode not in ("hedging", "netting"):
        margin_mode = "hedging"
    trade_mode = snap.trade_mode.lower() if snap.trade_mode else "demo"
    if trade_mode not in ("demo", "contest", "real"):
        trade_mode = "demo"
    currency = (snap.currency or "USD").upper()[:3]

    if acct is None:
        acct = MT5AccountRecord(
            login=snap.login,
            server=snap.server,
            currency=currency,
            margin_mode=margin_mode,
            trade_mode=trade_mode,
            last_verified_at=snap.reported_at,
        )
        db.add(acct)
        await db.flush()
    else:
        acct.currency = currency
        acct.margin_mode = margin_mode
        acct.trade_mode = trade_mode
        acct.last_verified_at = snap.reported_at
        await db.flush()
    return acct


async def _get_active_session(db: AsyncSession, mt5_account_id: int | None = None) -> TradingSessionV1Record | None:
    stmt = select(TradingSessionV1Record).where(TradingSessionV1Record.state.in_(RESERVING_STATES))
    if mt5_account_id is not None:
        stmt = stmt.where(TradingSessionV1Record.mt5_account_id == mt5_account_id)
    stmt = stmt.order_by(desc(TradingSessionV1Record.id)).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none()


def _extract_symbol_spec(snap: MT5AccountSnapshotRecord | None) -> tuple[InstrumentSpecification, Decimal]:
    raw = snap.symbol_spec if snap and isinstance(snap.symbol_spec, dict) else {}
    contract_size = _to_dec(raw.get("trade_contract_size"), "100")
    volume_min = _to_dec(raw.get("volume_min"), "0.01")
    volume_max = _to_dec(raw.get("volume_max"), "100")
    volume_step = _to_dec(raw.get("volume_step"), "0.01")
    tick_size = _to_dec(raw.get("trade_tick_size") or raw.get("point"), "0.01")
    if contract_size <= 0:
        contract_size = Decimal("100")
    if volume_min <= 0:
        volume_min = Decimal("0.01")
    if volume_step <= 0:
        volume_step = Decimal("0.01")
    if volume_max < volume_min:
        volume_max = Decimal("100")
    if tick_size <= 0:
        tick_size = Decimal("0.01")

    spec = InstrumentSpecification(
        symbol="XAUUSD",
        base_currency="XAU",
        quote_currency="USD",
        contract_size=contract_size,
        volume_min=volume_min,
        volume_max=volume_max,
        volume_step=volume_step,
    )
    return spec, tick_size


def _evaluate_intraday_signal(
    candles_m5: list[MarketCandleRecord],
    candles_m15: list[MarketCandleRecord],
    bid: Decimal,
    ask: Decimal,
    tick_size: Decimal,
    candles_h1: list[MarketCandleRecord] | None = None,
    candles_h4: list[MarketCandleRecord] | None = None,
    candles_m1: list[MarketCandleRecord] | None = None,
    recent_quotes: list[MarketQuoteRecord] | None = None,
) -> dict[str, Any]:
    """Causal H4->H1->M5->M1 hierarchical signal: H4 permission, H1 structure, M5 entry, M1 timing only."""
    if len(candles_m5) < 30 or len(candles_m15) < 30:
        return {"action": "HOLD", "reason": "Waiting for sufficient completed M5/M15 MT5 candles."}

    closes_m5 = [Decimal(c.close) for c in candles_m5]
    closes_m15 = [Decimal(c.close) for c in candles_m15]
    ema9_m5 = _ema(closes_m5, 9)
    ema21_m5 = _ema(closes_m5, 21)
    ema20_m15 = _ema(closes_m15, 20)
    atr_m5 = _atr(candles_m5, 14)
    adx_m15 = _adx(candles_m15, 14)

    if not ema9_m5 or not ema21_m5 or not ema20_m15 or atr_m5 is None or atr_m5 <= 0:
        return {"action": "HOLD", "reason": "Indicators warming up."}

    # 1. H4 Macro Directional Permission (when >= 55 H4 candles present)
    h4_bias: str | None = None
    htf_note = ""
    if candles_h4 and len(candles_h4) >= 55:
        closes_h4 = [Decimal(c.close) for c in candles_h4]
        ema50_h4 = _ema(closes_h4, 50)
        if ema50_h4:
            h4_c, h4_e = closes_h4[-1], ema50_h4[-1]
            h4_bias = "BUY" if h4_c > h4_e else ("SELL" if h4_c < h4_e else "FLAT")
            htf_note += f"H4 {h4_bias} ({h4_c:.2f} vs EMA50 {h4_e:.2f}); "

    # 2. H1 Structure & Trend Filter (when >= 55 H1 candles present)
    h1_bias: str | None = None
    if candles_h1 and len(candles_h1) >= 55:
        closes_h1 = [Decimal(c.close) for c in candles_h1]
        ema50_h1 = _ema(closes_h1, 50)
        if ema50_h1:
            h1_c, h1_e = closes_h1[-1], ema50_h1[-1]
            h1_bias = "BUY" if h1_c > h1_e else ("SELL" if h1_c < h1_e else "FLAT")
            htf_note += f"H1 {h1_bias} ({h1_c:.2f} vs EMA50 {h1_e:.2f}); "
        adx_h1 = _adx(candles_h1, 14)
        if adx_h1 is not None and adx_h1 < Decimal("18"):
            return {
                "action": "HOLD",
                "reason": f"{htf_note}H1 sideways chop filter active (H1 ADX14 {adx_h1:.1f} < 18.0).",
            }

    if h4_bias is not None and h1_bias is not None and h4_bias != h1_bias:
        return {
            "action": "HOLD",
            "reason": f"{htf_note}Higher-timeframe conflict (H4={h4_bias} vs H1={h1_bias}); standing aside.",
        }

    h1_note = htf_note

    if adx_m15 is not None and adx_m15 < Decimal("18"):
        return {
            "action": "HOLD",
            "reason": f"{h1_note}Sideways chop filter active (M15 ADX14 {adx_m15:.1f} < 18.0).",
        }

    fast_now = ema9_m5[-1]
    slow_now = ema21_m5[-1]
    m5_last = candles_m5[-1]
    m5_close = Decimal(m5_last.close)
    m5_open = Decimal(m5_last.open)
    m15_close = closes_m15[-1]
    m15_ema = ema20_m15[-1]

    # Pullback-to-value check: avoid chasing overextended M5 spikes (> 1.5 ATR away from EMA21)
    dist_from_value = abs(m5_close - slow_now)
    if dist_from_value > atr_m5 * Decimal("1.5"):
        return {
            "action": "HOLD",
            "reason": f"{h1_note}Overextended from M5 EMA21 ({dist_from_value:.2f} > 1.5x ATR {atr_m5 * Decimal('1.5'):.2f}); waiting for pullback.",
        }

    # Spike guard on M5 (and live forming bar) + M1 execution timing filter (never overrides H4/H1)
    live_mid = (bid + ask) / Decimal("2")
    spike_m5 = check_spike_exhaustion(candles_m5, atr_m5, live_mid)
    if spike_m5 is not None:
        return {"action": "HOLD", "reason": f"{h1_note}{spike_m5}"}

    m1_ctx = analyze_live_market_context(recent_quotes, candles_m1 or [], candles_m5, bid, ask)
    if candles_m1 and len(candles_m1) >= 16:
        atr_m1 = _atr(candles_m1, 14)
        if atr_m1 is not None and atr_m1 > Decimal("0"):
            spike_m1 = check_spike_exhaustion(candles_m1, atr_m1, live_mid)
            if spike_m1 is not None:
                return {"action": "HOLD", "reason": f"{h1_note}M1 timing blocked: {spike_m1}"}

    # Stop distance = 1.5 * ATR(14) clamped to [$2.50, $5.00]; 2.2R target (+1R auto breakeven trail)
    stop_dist = max(atr_m5 * Decimal("1.5"), Decimal("2.50"))
    stop_dist = min(stop_dist, Decimal("5.00"))
    tp_dist = stop_dist * Decimal("2.2")
    adx_str = f"ADX14 {adx_m15:.1f}" if adx_m15 is not None else "ADX n/a"

    # Bullish H4->H1->M5 alignment + Live Forming-Bar & M1 Falling-Knife Guard
    if (
        (h4_bias in (None, "BUY"))
        and (h1_bias in (None, "BUY"))
        and m15_close > m15_ema
        and fast_now > slow_now
        and m5_close > m5_open
    ):
        # Never buy a crashing forming M5 bar based on a stale previous green M5 close
        if live_mid < m5_close - atr_m5 * Decimal("0.45"):
            return {
                "action": "HOLD",
                "reason": (
                    f"{h1_note}Falling-knife guard blocked BUY: live price {live_mid:.2f} dropped "
                    f"{m5_close - live_mid:.2f} below last M5 close {m5_close:.2f} (> 0.45x ATR)."
                ),
            }
        if candles_m1 and len(candles_m1) >= 21:
            c1_list = [Decimal(c.close) for c in candles_m1]
            m1_e9_list = _ema(c1_list, 9)
            m1_e21_list = _ema(c1_list, 21)
            if m1_e9_list and m1_e21_list:
                if (m1_e9_list[-1] < m1_e21_list[-1] and live_mid < m1_e9_list[-1]) or (
                    Decimal(candles_m1[-1].close) < Decimal(candles_m1[-1].open) and live_mid < m1_e9_list[-1]
                ):
                    return {
                        "action": "HOLD",
                        "reason": (
                            f"{h1_note}M1 falling-knife guard blocked BUY: live price {live_mid:.2f} below "
                            f"M1 EMA9 {m1_e9_list[-1]:.2f}; waiting for M1 bullish reclaim."
                        ),
                    }
        if m1_ctx["tick_bias"] == "SELL":
            return {
                "action": "HOLD",
                "reason": f"{h1_note}M1 timing filter blocked BUY (live tick flow SELL {m1_ctx['tick_delta']:+.2f}).",
            }
        entry = ask
        sl = _quantize_price(entry - stop_dist, tick_size)
        tp = _quantize_price(entry + tp_dist, tick_size)
        return {
            "action": "BUY",
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "stop_distance": entry - sl,
            "atr_m5": atr_m5,
            "reason": f"{h1_note}M15 uptrend ({adx_str}) & M5 bullish pullback reclaim ({m5_close:.2f} > EMA21 {slow_now:.2f}).",
        }

    # Bearish H4->H1->M5 alignment + Live Forming-Bar & M1 Rip Guard
    if (
        (h4_bias in (None, "SELL"))
        and (h1_bias in (None, "SELL"))
        and m15_close < m15_ema
        and fast_now < slow_now
        and m5_close < m5_open
    ):
        if live_mid > m5_close + atr_m5 * Decimal("0.45"):
            return {
                "action": "HOLD",
                "reason": (
                    f"{h1_note}Reversal-rip guard blocked SELL: live price {live_mid:.2f} jumped "
                    f"{live_mid - m5_close:.2f} above last M5 close {m5_close:.2f} (> 0.45x ATR)."
                ),
            }
        if candles_m1 and len(candles_m1) >= 21:
            c1_list = [Decimal(c.close) for c in candles_m1]
            m1_e9_list = _ema(c1_list, 9)
            m1_e21_list = _ema(c1_list, 21)
            if m1_e9_list and m1_e21_list:
                if (m1_e9_list[-1] > m1_e21_list[-1] and live_mid > m1_e9_list[-1]) or (
                    Decimal(candles_m1[-1].close) > Decimal(candles_m1[-1].open) and live_mid > m1_e9_list[-1]
                ):
                    return {
                        "action": "HOLD",
                        "reason": (
                            f"{h1_note}M1 momentum guard blocked SELL: live price {live_mid:.2f} above "
                            f"M1 EMA9 {m1_e9_list[-1]:.2f}; waiting for M1 bearish reclaim."
                        ),
                    }
        if m1_ctx["tick_bias"] == "BUY":
            return {
                "action": "HOLD",
                "reason": f"{h1_note}M1 timing filter blocked SELL (live tick flow BUY {m1_ctx['tick_delta']:+.2f}).",
            }
        entry = bid
        sl = _quantize_price(entry + stop_dist, tick_size)
        tp = _quantize_price(entry - tp_dist, tick_size)
        return {
            "action": "SELL",
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "stop_distance": sl - entry,
            "atr_m5": atr_m5,
            "reason": f"{h1_note}M15 downtrend ({adx_str}) & M5 bearish pullback reclaim ({m5_close:.2f} < EMA21 {slow_now:.2f}).",
        }

    return {
        "action": "HOLD",
        "reason": f"{h1_note}Waiting for H1/M15/M5 pullback-reclaim alignment ({adx_str}; M15 {m15_close:.2f} vs EMA20 {m15_ema:.2f}).",
    }


def _compute_session_vwap(candles_m5: list[MarketCandleRecord], now_utc: datetime | None) -> Decimal | None:
    """Compute intraday UTC session VWAP from completed M5 candles."""
    if not candles_m5:
        return None
    target_date = now_utc.date() if now_utc is not None else getattr(candles_m5[-1], "timestamp", None)
    if isinstance(target_date, datetime):
        target_date = target_date.date()
    num = Decimal("0")
    den = Decimal("0")
    for c in candles_m5:
        ts = getattr(c, "timestamp", None)
        if target_date is not None and isinstance(ts, datetime) and ts.date() != target_date:
            continue
        vol = Decimal(getattr(c, "volume", 0) or 0)
        if vol <= 0:
            vol = Decimal("1")
        tp = (Decimal(c.high) + Decimal(c.low) + Decimal(c.close)) / Decimal("3")
        num += tp * vol
        den += vol
    if den <= 0:
        return None
    return num / den


def _evaluate_adaptive_ai_signal(
    candles_m1: list[MarketCandleRecord],
    candles_m5: list[MarketCandleRecord],
    candles_m15: list[MarketCandleRecord],
    candles_h1: list[MarketCandleRecord],
    candles_h4: list[MarketCandleRecord],
    bid: Decimal,
    ask: Decimal,
    tick_size: Decimal,
    recent_quotes: list[MarketQuoteRecord] | None = None,
    candles_d1: list[MarketCandleRecord] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Adaptive AI Multi-Strategy Regime Router (6-strategy dynamic selector).

    Analyzes H4/H1/M15/M5/M1 structure, Donchian breakouts, EMA value zones, ADX trend strength,
    ATR extension, and 20-bar S/R extremes, then dynamically selects the best strategy for the live regime:
      1. H4_MACRO_BREAKOUT       -> s3e_h4_donchian   (S3-E H4 Donchian-20 macro breakout, long-only)
      2. H1_VOLATILITY_BREAKOUT  -> s4a_h1_breakout   (S4-A bidirectional H1 Donchian-48 volatility breakout)
      3. HTF_TREND_ALIGNED       -> trend_3tf         (H4+H1 aligned trend continuation)
      4. BREAKOUT_EXPANSION      -> breakout_retest   (Plan B: confirmed M5 breakout + M1 momentum)
      5. INTRADAY_TREND_PULLBACK -> pullback_value    (Plan A: pullback to M5 EMA9/M1 EMA21 support/resistance)
      6. RANGE_REVERSION         -> mean_reversion_sr (Plan C: double-top/bottom rejection at key S/R)
    """
    if len(candles_m1) < 25 or len(candles_m5) < 30 or len(candles_m15) < 30:
        return {
            "action": "HOLD",
            "regime": "WARMING_UP",
            "selected_strategy": "none",
            "reason": "Adaptive AI warming up: waiting for completed M1/M5/M15 candles.",
        }

    closes_m1 = [Decimal(c.close) for c in candles_m1]
    highs_m1 = [Decimal(c.high) for c in candles_m1]
    lows_m1 = [Decimal(c.low) for c in candles_m1]
    closes_m5 = [Decimal(c.close) for c in candles_m5]
    highs_m5 = [Decimal(c.high) for c in candles_m5]
    lows_m5 = [Decimal(c.low) for c in candles_m5]
    vols_m5 = [Decimal(getattr(c, "volume", 0) or 0) for c in candles_m5]
    closes_m15 = [Decimal(c.close) for c in candles_m15]

    ema9_m1 = _ema(closes_m1, 9)
    ema21_m1 = _ema(closes_m1, 21)
    ema9_m5 = _ema(closes_m5, 9)
    ema21_m5 = _ema(closes_m5, 21)
    ema20_m15 = _ema(closes_m15, 20)
    atr_m5 = _atr(candles_m5, 14)
    adx_m5 = _adx(candles_m5, 14)
    adx_m15 = _adx(candles_m15, 14)

    if not ema9_m1 or not ema21_m1 or not ema9_m5 or not ema21_m5 or not ema20_m15 or atr_m5 is None or atr_m5 <= 0:
        return {
            "action": "HOLD",
            "regime": "WARMING_UP",
            "selected_strategy": "none",
            "reason": "Adaptive AI indicators warming up.",
        }

    live_mid = (bid + ask) / Decimal("2")
    m1_last = candles_m1[-1]
    m1_prev = candles_m1[-2]
    m1_close = Decimal(m1_last.close)
    m1_open = Decimal(m1_last.open)
    m1_low = Decimal(m1_last.low)
    m1_high = Decimal(m1_last.high)
    m5_last = candles_m5[-1]
    m5_close = Decimal(m5_last.close)
    m5_open = Decimal(m5_last.open)
    m15_close = closes_m15[-1]

    m1_e9 = ema9_m1[-1]
    m1_e21 = ema21_m1[-1]
    m5_e9 = ema9_m5[-1]
    m5_e21 = ema21_m5[-1]
    m15_e20 = ema20_m15[-1]

    # Higher-timeframe context (H4 & H1)
    h4_bias: str | None = None
    h4_e21: Decimal | None = None
    if len(candles_h4) >= 55:
        closes_h4 = [Decimal(c.close) for c in candles_h4]
        e50_h4 = _ema(closes_h4, 50)
        e21_h4 = _ema(closes_h4, 21)
        if e50_h4:
            h4_bias = "BUY" if closes_h4[-1] > e50_h4[-1] else ("SELL" if closes_h4[-1] < e50_h4[-1] else "FLAT")
        if e21_h4:
            h4_e21 = e21_h4[-1]

    h1_bias: str | None = None
    h1_e50: Decimal | None = None
    adx_h1: Decimal | None = None
    if len(candles_h1) >= 55:
        closes_h1 = [Decimal(c.close) for c in candles_h1]
        e50_h1 = _ema(closes_h1, 50)
        if e50_h1:
            h1_e50 = e50_h1[-1]
            h1_bias = "BUY" if closes_h1[-1] > h1_e50 else ("SELL" if closes_h1[-1] < h1_e50 else "FLAT")
        adx_h1 = _adx(candles_h1, 14)

    m1_ctx = analyze_live_market_context(recent_quotes, candles_m1 or [], candles_m5, bid, ask)
    spike_m5 = check_spike_exhaustion(candles_m5, atr_m5, live_mid)

    # Key 20-bar M5 structure levels (prior 20 bars vs current bar)
    hi20 = max(highs_m5[-20:])
    lo20 = min(lows_m5[-20:])
    hi20_prev = max(highs_m5[-21:-1]) if len(highs_m5) >= 21 else hi20
    lo20_prev = min(lows_m5[-21:-1]) if len(lows_m5) >= 21 else lo20
    m1_swing_low = min(lows_m1[-10:])
    m1_swing_high = max(highs_m1[-10:])
    avg_vol_m5 = (sum(vols_m5[-21:-1]) / Decimal(len(vols_m5[-21:-1]))) if len(vols_m5) >= 21 else Decimal("0")

    ext_ratio = abs(live_mid - m5_e21) / atr_m5 if atr_m5 > 0 else Decimal("0")
    vwap = _compute_session_vwap(candles_m5, now_utc)
    pdh = Decimal(candles_d1[-1].high) if candles_d1 else None
    pdl = Decimal(candles_d1[-1].low) if candles_d1 else None
    late_ny_chop = bool(now_utc is not None and now_utc.hour >= 17)
    adx_bonus = Decimal("4") if late_ny_chop else Decimal("0")
    max_ext_pullback = Decimal("1.15") if late_ny_chop else Decimal("1.35")

    htf_aligned = h4_bias in ("BUY", "SELL") and h1_bias == h4_bias and (adx_h1 is None or adx_h1 >= Decimal("18"))
    htf_strong_bull = h4_bias == "BUY" and h1_bias == "BUY" and m15_close > m15_e20
    htf_strong_bear = h4_bias == "SELL" and h1_bias == "SELL" and m15_close < m15_e20
    intraday_bull = (
        m5_e9 > m5_e21
        and m15_close > m15_e20
        and (adx_m5 is not None and adx_m5 >= Decimal("24") + adx_bonus)
        and (adx_m15 is not None and adx_m15 >= Decimal("22") + adx_bonus)
    )
    intraday_bear = (
        m5_e9 < m5_e21
        and m15_close < m15_e20
        and (adx_m5 is not None and adx_m5 >= Decimal("24") + adx_bonus)
        and (adx_m15 is not None and adx_m15 >= Decimal("22") + adx_bonus)
    )

    def _cap_tp(side: str, entry: Decimal, raw_tp: Decimal, stop_dist: Decimal) -> Decimal:
        """Respect major HTF resistance/support (H4 EMA21, H1 EMA50, PDH/PDL) if >= 1.35R away."""
        min_tp_dist = stop_dist * Decimal("1.35")
        if side == "BUY":
            candidates = [lvl for lvl in (h4_e21, h1_e50, pdh) if lvl is not None and lvl > entry + min_tp_dist]
            if candidates:
                nearest = min(candidates)
                if nearest < raw_tp:
                    return _quantize_price(nearest, tick_size)
        else:
            candidates = [lvl for lvl in (h4_e21, h1_e50, pdl) if lvl is not None and lvl < entry - min_tp_dist]
            if candidates:
                nearest = max(candidates)
                if nearest > raw_tp:
                    return _quantize_price(nearest, tick_size)
        return _quantize_price(raw_tp, tick_size)

    def _score_confidence(side: str, strategy_tag: str) -> int:
        """Compute transparent 0-100 multi-factor AI confluence score."""
        score = 45
        if h4_bias == side:
            score += 12
        if h1_bias == side:
            score += 10
        if adx_m15 is not None and adx_m15 >= Decimal("25"):
            score += 8
        if adx_m5 is not None and adx_m5 >= Decimal("24"):
            score += 7
        if ext_ratio <= Decimal("1.05"):
            score += 8
        if vwap is not None and ((side == "BUY" and live_mid >= vwap - atr_m5 * Decimal("0.35")) or (side == "SELL" and live_mid <= vwap + atr_m5 * Decimal("0.35"))):
            score += 5
        if m1_ctx["tick_bias"] == side:
            score += 5
        if strategy_tag in ("s3e_h4_donchian", "s4a_h1_breakout"):
            score += 5
        return min(score, 98)

    # ------------------------------------------------------------------
    # REGIME 0A: H4_MACRO_BREAKOUT -> Strategy: s3e_h4_donchian (S3-E)
    # ------------------------------------------------------------------
    if len(candles_h4) >= 55 and spike_m5 is None:
        h4_last_close = Decimal(candles_h4[-1].close)
        h4_donch20_hi = max(Decimal(c.high) for c in candles_h4[-21:-1])
        if (
            h4_bias == "BUY"
            and h4_last_close > h4_donch20_hi
            and live_mid >= h4_donch20_hi - atr_m5 * Decimal("0.50")
            and m1_close > m1_open
            and m1_ctx["tick_bias"] != "SELL"
        ):
            entry = ask
            stop_dist = max(min(atr_m5 * Decimal("1.6"), Decimal("5.00")), Decimal("2.50"))
            sl = _quantize_price(entry - stop_dist, tick_size)
            tp = _quantize_price(entry + stop_dist * Decimal("2.2"), tick_size)
            return {
                "action": "BUY",
                "regime": "H4_MACRO_BREAKOUT",
                "selected_strategy": "s3e_h4_donchian",
                "confidence": _score_confidence("BUY", "s3e_h4_donchian"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "stop_distance": entry - sl,
                "atr_m5": atr_m5,
                "reason": (
                    f"[AI -> s3e_h4_donchian | H4_MACRO_BREAKOUT] S3-E BUY: H4 closed above 20-bar Donchian high "
                    f"{h4_donch20_hi:.2f} ({h4_last_close:.2f}) + M1 bullish confirm; SL {sl:.2f}, TP {tp:.2f} (2.2R)."
                ),
            }

    # ------------------------------------------------------------------
    # REGIME 0B: H1_VOLATILITY_BREAKOUT -> Strategy: s4a_h1_breakout (S4-A)
    # ------------------------------------------------------------------
    if len(candles_h1) >= 55 and adx_h1 is not None and adx_h1 >= Decimal("20") and spike_m5 is None:
        h1_last_close = Decimal(candles_h1[-1].close)
        h1_donch48_hi = max(Decimal(c.high) for c in candles_h1[-49:-1])
        h1_donch48_lo = min(Decimal(c.low) for c in candles_h1[-49:-1])
        if (
            h4_bias == "BUY"
            and h1_last_close > h1_donch48_hi
            and live_mid >= h1_donch48_hi - atr_m5 * Decimal("0.50")
            and m1_close > m1_open
            and m1_ctx["tick_bias"] != "SELL"
        ):
            entry = ask
            stop_dist = max(min(atr_m5 * Decimal("1.5"), Decimal("5.00")), Decimal("2.50"))
            sl = _quantize_price(entry - stop_dist, tick_size)
            tp = _cap_tp("BUY", entry, entry + stop_dist * Decimal("2.0"), stop_dist)
            return {
                "action": "BUY",
                "regime": "H1_VOLATILITY_BREAKOUT",
                "selected_strategy": "s4a_h1_breakout",
                "confidence": _score_confidence("BUY", "s4a_h1_breakout"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "stop_distance": entry - sl,
                "atr_m5": atr_m5,
                "reason": (
                    f"[AI -> s4a_h1_breakout | H1_VOLATILITY_BREAKOUT] S4-A BUY: H1 broke 48-bar high "
                    f"{h1_donch48_hi:.2f} (H1 ADX {adx_h1:.1f}) + M1 confirm; SL {sl:.2f}, TP {tp:.2f}."
                ),
            }
        if (
            h4_bias == "SELL"
            and h1_last_close < h1_donch48_lo
            and live_mid <= h1_donch48_lo + atr_m5 * Decimal("0.50")
            and m1_close < m1_open
            and m1_ctx["tick_bias"] != "BUY"
        ):
            entry = bid
            stop_dist = max(min(atr_m5 * Decimal("1.5"), Decimal("5.00")), Decimal("2.50"))
            sl = _quantize_price(entry + stop_dist, tick_size)
            tp = _cap_tp("SELL", entry, entry - stop_dist * Decimal("2.0"), stop_dist)
            return {
                "action": "SELL",
                "regime": "H1_VOLATILITY_BREAKOUT",
                "selected_strategy": "s4a_h1_breakout",
                "confidence": _score_confidence("SELL", "s4a_h1_breakout"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "stop_distance": sl - entry,
                "atr_m5": atr_m5,
                "reason": (
                    f"[AI -> s4a_h1_breakout | H1_VOLATILITY_BREAKOUT] S4-A SELL: H1 broke 48-bar low "
                    f"{h1_donch48_lo:.2f} (H1 ADX {adx_h1:.1f}) + M1 confirm; SL {sl:.2f}, TP {tp:.2f}."
                ),
            }

    # ------------------------------------------------------------------
    # REGIME 1: HTF_TREND_ALIGNED -> Strategy: trend_3tf (with M1 candle confirmation)
    # ------------------------------------------------------------------
    if htf_aligned:
        base_sig = _evaluate_intraday_signal(
            candles_m5,
            candles_m15,
            bid,
            ask,
            tick_size,
            candles_h1=candles_h1,
            candles_h4=candles_h4,
            candles_m1=candles_m1,
            recent_quotes=recent_quotes,
        )
        m1_dir_ok = (
            (base_sig["action"] == "BUY" and m1_close > m1_open and live_mid >= m1_e9)
            or (base_sig["action"] == "SELL" and m1_close < m1_open and live_mid <= m1_e9)
        )
        if base_sig["action"] in ("BUY", "SELL") and m1_dir_ok:
            conf = _score_confidence(base_sig["action"], "trend_3tf")
            if conf >= 60:
                base_sig["regime"] = "HTF_TREND_ALIGNED"
                base_sig["selected_strategy"] = "trend_3tf"
                base_sig["confidence"] = conf
                base_sig["reason"] = f"[AI -> trend_3tf | HTF_TREND_ALIGNED | {conf}%] {base_sig['reason']}"
                return base_sig

    # ------------------------------------------------------------------
    # REGIME 2: BREAKOUT_EXPANSION -> Strategy: breakout_retest (Plan B)
    # Blocks counter-HTF breakouts and requires strong body displacement (>= 55%) to avoid liquidity-sweep traps.
    # ------------------------------------------------------------------
    if spike_m5 is None and adx_m5 is not None and adx_m5 >= Decimal("22") + adx_bonus:
        vol_ok = avg_vol_m5 <= 0 or vols_m5[-1] >= avg_vol_m5 * Decimal("0.95")
        m5_range = Decimal(m5_last.high) - Decimal(m5_last.low)
        m5_body = abs(m5_close - m5_open)
        displacement_ok = m5_range > 0 and (m5_body / m5_range) >= Decimal("0.55")
        min_break_margin = max(Decimal("0.35"), atr_m5 * Decimal("0.12"))

        # Bullish breakout: never buy against strong H4+H1+M15 bear trend; require displacement & M1 momentum
        if (
            not htf_strong_bear
            and displacement_ok
            and m5_close > hi20_prev + min_break_margin
            and m5_close > m5_open
            and live_mid >= hi20_prev
            and live_mid >= m5_close - Decimal("0.35")
            and m1_close > m1_open
            and live_mid >= m1_e9
            and ext_ratio <= Decimal("1.45")
            and vol_ok
            and m1_ctx["tick_bias"] != "SELL"
        ):
            entry = ask
            raw_sl = min(hi20_prev - atr_m5 * Decimal("0.35"), m1_swing_low - Decimal("0.30"))
            stop_dist = max(min(entry - raw_sl, atr_m5 * Decimal("1.6")), max(atr_m5 * Decimal("1.0"), Decimal("2.50")))
            sl = _quantize_price(entry - stop_dist, tick_size)
            tp = _cap_tp("BUY", entry, entry + stop_dist * Decimal("1.8"), stop_dist)
            return {
                "action": "BUY",
                "regime": "BREAKOUT_EXPANSION",
                "selected_strategy": "breakout_retest",
                "confidence": _score_confidence("BUY", "breakout_retest"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "stop_distance": entry - sl,
                "atr_m5": atr_m5,
                "reason": (
                    f"[AI -> breakout_retest | BREAKOUT_EXPANSION] Plan B BUY: M5 displacement close above 20-bar high "
                    f"{hi20_prev:.2f} ({m5_close:.2f}, body {int((m5_body / m5_range) * 100)}%, M5 ADX {adx_m5:.1f}); SL {sl:.2f}, TP {tp:.2f}."
                ),
            }
        # Bearish breakout: never sell against strong H4+H1+M15 bull trend; require displacement & M1 momentum
        if (
            not htf_strong_bull
            and displacement_ok
            and m5_close < lo20_prev - min_break_margin
            and m5_close < m5_open
            and live_mid <= lo20_prev
            and live_mid <= m5_close + Decimal("0.35")
            and m1_close < m1_open
            and live_mid <= m1_e9
            and ext_ratio <= Decimal("1.45")
            and vol_ok
            and m1_ctx["tick_bias"] != "BUY"
        ):
            entry = bid
            raw_sl = max(lo20_prev + atr_m5 * Decimal("0.35"), m1_swing_high + Decimal("0.30"))
            stop_dist = max(min(raw_sl - entry, atr_m5 * Decimal("1.6")), max(atr_m5 * Decimal("1.0"), Decimal("2.50")))
            sl = _quantize_price(entry + stop_dist, tick_size)
            tp = _cap_tp("SELL", entry, entry - stop_dist * Decimal("1.8"), stop_dist)
            return {
                "action": "SELL",
                "regime": "BREAKOUT_EXPANSION",
                "selected_strategy": "breakout_retest",
                "confidence": _score_confidence("SELL", "breakout_retest"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": tp,
                "stop_distance": sl - entry,
                "atr_m5": atr_m5,
                "reason": (
                    f"[AI -> breakout_retest | BREAKOUT_EXPANSION] Plan B SELL: M5 displacement close below 20-bar low "
                    f"{lo20_prev:.2f} ({m5_close:.2f}, body {int((m5_body / m5_range) * 100)}%, M5 ADX {adx_m5:.1f}); SL {sl:.2f}, TP {tp:.2f}."
                ),
            }

    # ------------------------------------------------------------------
    # REGIME 3: INTRADAY_TREND_PULLBACK -> Strategy: pullback_value (Plan A)
    # Includes PDH/PDL resistance guards, Intraday VWAP confluence, and Liquidity-Sweep Reclaim detection.
    # ------------------------------------------------------------------
    if intraday_bull or intraday_bear:
        side = "BUY" if intraday_bull else "SELL"
        near_top_res = side == "BUY" and (
            (hi20 - live_mid) <= atr_m5 * Decimal("0.30")
            or (h1_e50 is not None and abs(live_mid - h1_e50) <= atr_m5 * Decimal("0.25") and live_mid <= h1_e50 + Decimal("0.50"))
            or (pdh is not None and Decimal("0") <= (pdh - live_mid) <= atr_m5 * Decimal("0.30"))
        )
        near_bot_sup = side == "SELL" and (
            (live_mid - lo20) <= atr_m5 * Decimal("0.30")
            or (h1_e50 is not None and abs(live_mid - h1_e50) <= atr_m5 * Decimal("0.25") and live_mid >= h1_e50 - Decimal("0.50"))
            or (pdl is not None and Decimal("0") <= (live_mid - pdl) <= atr_m5 * Decimal("0.30"))
        )

        if spike_m5 is not None:
            return {
                "action": "HOLD",
                "regime": "INTRADAY_TREND_PULLBACK",
                "selected_strategy": "pullback_value",
                "reason": f"[AI -> pullback_value | INTRADAY_TREND_PULLBACK] {spike_m5}",
            }

        zone_low = min(m5_e9, m1_e21)
        zone_high = max(m5_e9, m1_e21)
        vwap_note = f", VWAP {vwap:.2f}" if vwap is not None else ""

        if ext_ratio > max_ext_pullback or near_top_res or near_bot_sup:
            return {
                "action": "HOLD",
                "regime": "INTRADAY_TREND_PULLBACK",
                "selected_strategy": "pullback_value",
                "reason": (
                    f"[AI -> pullback_value | INTRADAY_TREND_PULLBACK] Plan A {side} armed "
                    f"(M5 ADX {adx_m5:.1f}, M15 ADX {adx_m15:.1f}{vwap_note}), but price {live_mid:.2f} is stretched "
                    f"({ext_ratio:.2f}x ATR from M5 EMA21 {m5_e21:.2f}) / near key S/R "
                    f"({hi20:.2f} / H1 EMA50 {h1_e50 if h1_e50 is not None else Decimal('0'):.2f}); "
                    f"waiting for pullback to value zone {zone_low:.2f}–{zone_high:.2f}."
                ),
            }

        # Check pullback into M5 EMA9 / M1 EMA21 / VWAP value zone OR bullish/bearish liquidity sweep reclaim
        if side == "BUY":
            in_value = (live_mid <= m5_e9 + atr_m5 * Decimal("0.45")) and (live_mid >= m5_e21 - atr_m5 * Decimal("0.25"))
            swept_low = Decimal(m5_last.low) < lo20_prev and live_mid > lo20_prev
            m1_bounce = (m1_close > m1_open and live_mid >= m1_e9) or (
                m1_low <= m1_e21 + Decimal("0.40") and m1_close > m1_e21 and live_mid > m1_close
            )
            if (in_value or swept_low) and m1_bounce and m1_ctx["tick_bias"] != "SELL":
                entry = ask
                raw_sl = min(m5_e21 - Decimal("0.30"), m1_swing_low - Decimal("0.35"))
                stop_dist = max(min(entry - raw_sl, atr_m5 * Decimal("1.6")), max(atr_m5 * Decimal("0.95"), Decimal("2.50")))
                sl = _quantize_price(entry - stop_dist, tick_size)
                tp = _cap_tp("BUY", entry, entry + stop_dist * Decimal("1.75"), stop_dist)
                trigger_tag = "liquidity-sweep reclaim" if swept_low else f"pullback into value ({zone_low:.2f}–{zone_high:.2f})"
                return {
                    "action": "BUY",
                    "regime": "INTRADAY_TREND_PULLBACK",
                    "selected_strategy": "pullback_value",
                    "confidence": _score_confidence("BUY", "pullback_value"),
                    "entry_price": entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "stop_distance": entry - sl,
                    "atr_m5": atr_m5,
                    "reason": (
                        f"[AI -> pullback_value | INTRADAY_TREND_PULLBACK] Plan A BUY triggered: "
                        f"{trigger_tag} + M1 bullish bounce "
                        f"(M5 ADX {adx_m5:.1f}, ext {ext_ratio:.2f}x ATR{vwap_note}); SL {sl:.2f}, TP {tp:.2f}."
                    ),
                }
        else:
            in_value = (live_mid >= m5_e9 - atr_m5 * Decimal("0.45")) and (live_mid <= m5_e21 + atr_m5 * Decimal("0.25"))
            swept_high = Decimal(m5_last.high) > hi20_prev and live_mid < hi20_prev
            m1_reject = (m1_close < m1_open and live_mid <= m1_e9) or (
                m1_high >= m1_e21 - Decimal("0.40") and m1_close < m1_e21 and live_mid < m1_close
            )
            if (in_value or swept_high) and m1_reject and m1_ctx["tick_bias"] != "BUY":
                entry = bid
                raw_sl = max(m5_e21 + Decimal("0.30"), m1_swing_high + Decimal("0.35"))
                stop_dist = max(min(raw_sl - entry, atr_m5 * Decimal("1.6")), max(atr_m5 * Decimal("0.95"), Decimal("2.50")))
                sl = _quantize_price(entry + stop_dist, tick_size)
                tp = _cap_tp("SELL", entry, entry - stop_dist * Decimal("1.75"), stop_dist)
                trigger_tag = "liquidity-sweep rejection" if swept_high else f"pullback into value ({zone_low:.2f}–{zone_high:.2f})"
                return {
                    "action": "SELL",
                    "regime": "INTRADAY_TREND_PULLBACK",
                    "selected_strategy": "pullback_value",
                    "confidence": _score_confidence("SELL", "pullback_value"),
                    "entry_price": entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "stop_distance": sl - entry,
                    "atr_m5": atr_m5,
                    "reason": (
                        f"[AI -> pullback_value | INTRADAY_TREND_PULLBACK] Plan A SELL triggered: "
                        f"{trigger_tag} + M1 bearish rejection "
                        f"(M5 ADX {adx_m5:.1f}, ext {ext_ratio:.2f}x ATR{vwap_note}); SL {sl:.2f}, TP {tp:.2f}."
                    ),
                }

        return {
            "action": "HOLD",
            "regime": "INTRADAY_TREND_PULLBACK",
            "selected_strategy": "pullback_value",
            "reason": (
                f"[AI -> pullback_value | INTRADAY_TREND_PULLBACK] Plan A {side} in value zone "
                f"({zone_low:.2f}–{zone_high:.2f}); waiting for M1 confirmation candle (price {live_mid:.2f})."
            ),
        }

    # ------------------------------------------------------------------
    # REGIME 4: RANGE_REVERSION -> Strategy: mean_reversion_sr (Plan C)
    # ------------------------------------------------------------------
    is_range_or_conflict = (adx_m15 is not None and adx_m15 < Decimal("22")) or (h4_bias != h1_bias)
    if is_range_or_conflict and spike_m5 is None:
        # Bearish double-top rejection near hi20 with M1 break below previous M1 low
        near_hi20 = (hi20 - max(m1_high, Decimal(m1_prev.high))) <= atr_m5 * Decimal("0.35")
        room_to_mean_sell = bid - m5_e21
        if (
            near_hi20
            and m1_close < m1_open
            and m1_close < Decimal(m1_prev.low)
            and room_to_mean_sell >= atr_m5 * Decimal("1.1")
            and m1_ctx["tick_bias"] != "BUY"
        ):
            entry = bid
            stop_dist = max((hi20 + atr_m5 * Decimal("0.40")) - entry, Decimal("2.50"))
            if room_to_mean_sell >= stop_dist * Decimal("1.25"):
                sl = _quantize_price(entry + stop_dist, tick_size)
                tp = _quantize_price(m5_e21, tick_size)
                return {
                    "action": "SELL",
                    "regime": "RANGE_REVERSION",
                    "selected_strategy": "mean_reversion_sr",
                    "confidence": _score_confidence("SELL", "mean_reversion_sr"),
                    "entry_price": entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "stop_distance": sl - entry,
                    "atr_m5": atr_m5,
                    "reason": (
                        f"[AI -> mean_reversion_sr | RANGE_REVERSION] Plan C SELL: rejection off 20-bar high "
                        f"{hi20:.2f} + M1 structure break; targeting M5 EMA21 {tp:.2f} (SL {sl:.2f})."
                    ),
                }

        # Bullish double-bottom rejection near lo20 with M1 break above previous M1 high
        near_lo20 = (min(m1_low, Decimal(m1_prev.low)) - lo20) <= atr_m5 * Decimal("0.35")
        room_to_mean_buy = m5_e21 - ask
        if (
            near_lo20
            and m1_close > m1_open
            and m1_close > Decimal(m1_prev.high)
            and room_to_mean_buy >= atr_m5 * Decimal("1.1")
            and m1_ctx["tick_bias"] != "SELL"
        ):
            entry = ask
            stop_dist = max(entry - (lo20 - atr_m5 * Decimal("0.40")), Decimal("2.50"))
            if room_to_mean_buy >= stop_dist * Decimal("1.25"):
                sl = _quantize_price(entry - stop_dist, tick_size)
                tp = _quantize_price(m5_e21, tick_size)
                return {
                    "action": "BUY",
                    "regime": "RANGE_REVERSION",
                    "selected_strategy": "mean_reversion_sr",
                    "confidence": _score_confidence("BUY", "mean_reversion_sr"),
                    "entry_price": entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "stop_distance": entry - sl,
                    "atr_m5": atr_m5,
                    "reason": (
                        f"[AI -> mean_reversion_sr | RANGE_REVERSION] Plan C BUY: bounce off 20-bar low "
                        f"{lo20:.2f} + M1 structure break; targeting M5 EMA21 {tp:.2f} (SL {sl:.2f})."
                    ),
                }

    return {
        "action": "HOLD",
        "regime": "CHOP_STAND_ASIDE",
        "selected_strategy": "none",
        "reason": (
            f"[AI -> stand_aside | CHOP_STAND_ASIDE] No high-edge setup across trend_3tf, pullback_value, "
            f"breakout_retest, or mean_reversion_sr (H4={h4_bias}, H1={h1_bias}, M15 ADX={adx_m15:.1f}, "
            f"M5 ADX={adx_m5:.1f}, range {lo20:.2f}–{hi20:.2f})."
        ),
    }


CANDLE_MAX_AGE_SECONDS: dict[str, int] = {
    "1m": 5 * 60,
    "5m": 20 * 60,
    "15m": 45 * 60,
    "1h": 3 * 3600,
    "4h": 10 * 3600,
}


async def _load_strategy_market_inputs(db: AsyncSession) -> dict[str, Any]:
    """Single canonical loader for quotes and completed MT5 candles used by BOTH execution and UI preview."""
    recent_quotes = list(
        reversed(
            (
                await db.execute(
                    select(MarketQuoteRecord)
                    .where(MarketQuoteRecord.instrument == "XAUUSD", MarketQuoteRecord.source == "mt5")
                    .order_by(desc(MarketQuoteRecord.timestamp))
                    .limit(12)
                )
            ).scalars().all()
        )
    )

    async def _load_tf(tf: str, limit: int) -> list[MarketCandleRecord]:
        return list(
            reversed(
                (
                    await db.execute(
                        select(MarketCandleRecord)
                        .where(
                            MarketCandleRecord.instrument == "XAUUSD",
                            MarketCandleRecord.timeframe == tf,
                            MarketCandleRecord.source == "mt5",
                            MarketCandleRecord.is_complete.is_(True),
                        )
                        .order_by(desc(MarketCandleRecord.timestamp))
                        .limit(limit)
                    )
                ).scalars().all()
            )
        )

    return {
        "recent_quotes": recent_quotes,
        "m1": await _load_tf("1m", 40),
        "m5": await _load_tf("5m", 60),
        "m15": await _load_tf("15m", 40),
        "h1": await _load_tf("1h", 65),
        "h4": await _load_tf("4h", 65),
        "d1": await _load_tf("1d", 5),
    }


def _check_candle_staleness(tf: str, candles: list[MarketCandleRecord], now_utc: datetime) -> str | None:
    if not candles:
        return f"Unavailable: required {tf} MT5 candles are missing."
    last_ts = getattr(candles[-1], "timestamp", None)
    if isinstance(last_ts, datetime):
        max_age = CANDLE_MAX_AGE_SECONDS.get(tf, 3600)
        age_sec = (now_utc - last_ts).total_seconds()
        if age_sec > max_age:
            return f"Unavailable: {tf} MT5 candles are stale ({int(age_sec)}s > {max_age}s limit)."
    return None


def evaluate_session_signal(
    *,
    strategy_mode: str,
    inputs: dict[str, Any],
    now_utc: datetime,
    tick_size: Decimal,
) -> dict[str, Any]:
    """Single canonical signal evaluator shared by tick_auto_trading_sessions and get_auto_trading_state.

    Fails closed (action='UNAVAILABLE') whenever live quotes, required H4/H1 higher-timeframe
    candles, or candle freshness checks fail.
    """
    recent_quotes = inputs.get("recent_quotes") or []
    latest_quote = recent_quotes[-1] if recent_quotes else None
    if latest_quote is None or (now_utc - latest_quote.timestamp) > timedelta(seconds=15):
        return {
            "action": "UNAVAILABLE",
            "reason": "Unavailable: live MT5 quote missing or stale (> 15s).",
        }

    bid = Decimal(latest_quote.bid)
    ask = Decimal(latest_quote.ask)
    guard_block = check_market_entry_guards(now_utc, bid, ask)
    if guard_block is not None:
        return {"action": "HOLD", "reason": guard_block}

    news_status = check_news_blackout(now_utc)
    if news_status.is_blocked and news_status.reason:
        return {"action": "HOLD", "reason": news_status.reason}

    strat = (strategy_mode or "trend_3tf").strip().lower()
    m1_rows = inputs.get("m1") or []
    m5_rows = inputs.get("m5") or []
    m15_rows = inputs.get("m15") or []
    h1_rows = inputs.get("h1") or []
    h4_rows = inputs.get("h4") or []

    if strat == "fast_scalp":
        if not is_fast_scalp_enabled():
            return {
                "action": "UNAVAILABLE",
                "reason": "Unavailable: experimental fast_scalp strategy is disabled.",
            }
        for tf, rows, min_n in (("1m", m1_rows, 20), ("5m", m5_rows, 25)):
            if len(rows) < min_n:
                return {"action": "UNAVAILABLE", "reason": f"Unavailable: insufficient completed {tf} MT5 candles ({len(rows)}/{min_n})."}
            stale_err = _check_candle_staleness(tf, rows, now_utc)
            if stale_err is not None:
                return {"action": "UNAVAILABLE", "reason": stale_err}
        return _evaluate_fast_scalp_signal(
            m1_rows, m5_rows, bid, ask, tick_size, recent_quotes=recent_quotes
        )

    if strat == "adaptive_ai":
        for tf, rows, min_n in (("4h", h4_rows, 55), ("1h", h1_rows, 55), ("15m", m15_rows, 30), ("5m", m5_rows, 30), ("1m", m1_rows, 25)):
            if len(rows) < min_n:
                return {
                    "action": "UNAVAILABLE",
                    "regime": "DATA_UNAVAILABLE",
                    "selected_strategy": "none",
                    "reason": f"Unavailable: required {tf} MT5 candles missing ({len(rows)}/{min_n}).",
                }
            stale_err = _check_candle_staleness(tf, rows, now_utc)
            if stale_err is not None:
                return {
                    "action": "UNAVAILABLE",
                    "regime": "DATA_STALE",
                    "selected_strategy": "none",
                    "reason": stale_err,
                }
        return _evaluate_adaptive_ai_signal(
            m1_rows,
            m5_rows,
            m15_rows,
            h1_rows,
            h4_rows,
            bid,
            ask,
            tick_size,
            recent_quotes=recent_quotes,
            candles_d1=inputs.get("d1") or [],
            now_utc=now_utc,
        )

    # Active baseline (trend_3tf): fail closed if required higher-timeframe H4/H1 or M15/M5 data is missing or stale
    for tf, rows, min_n in (("4h", h4_rows, 55), ("1h", h1_rows, 55), ("15m", m15_rows, 30), ("5m", m5_rows, 30)):
        if len(rows) < min_n:
            return {
                "action": "UNAVAILABLE",
                "reason": f"Unavailable: required {tf} MT5 candles missing ({len(rows)}/{min_n}).",
            }
        stale_err = _check_candle_staleness(tf, rows, now_utc)
        if stale_err is not None:
            return {"action": "UNAVAILABLE", "reason": stale_err}

    return _evaluate_intraday_signal(
        m5_rows,
        m15_rows,
        bid,
        ask,
        tick_size,
        candles_h1=h1_rows,
        candles_h4=h4_rows,
        candles_m1=m1_rows,
        recent_quotes=recent_quotes,
    )


async def start_mode2_session(
    db: AsyncSession,
    *,
    budget_amount: Decimal,
    duration_minutes: int,
    risk_profile_name: str,
    strategy_mode: str = "trend_3tf",
    consent_acknowledged: bool,
    actor: str = "client",
) -> dict[str, Any]:
    """Validate MT5 account, reserve atomically, and start a Mode 2 autonomous session."""
    strat_key = (strategy_mode or "trend_3tf").strip().lower()
    if strat_key not in VALID_STRATEGY_MODES:
        raise SessionEngineError(
            f"Unknown strategy_mode '{strategy_mode}'. Valid options: {', '.join(VALID_STRATEGY_MODES)}."
        )
    if strat_key == "fast_scalp" and not is_fast_scalp_enabled():
        raise SessionEngineError(
            "Experimental fast_scalp strategy is disabled (ENABLE_EXPERIMENTAL_FAST_SCALP=false)."
        )
    if not consent_acknowledged:
        raise SessionEngineError(
            "Explicit client consent is required before starting autonomous trading."
        )
    if budget_amount < Decimal("100"):
        raise SessionEngineError("Session budget must be at least 100.")
    if duration_minutes < 5 or duration_minutes > 1440:
        raise SessionEngineError("Duration must be between 5 and 1440 minutes.")

    profile_key = risk_profile_name.strip().lower()
    profile = (
        await db.execute(
            select(RiskProfileRecord)
            .where(RiskProfileRecord.name == profile_key, RiskProfileRecord.is_active.is_(True))
            .order_by(desc(RiskProfileRecord.version))
            .limit(1)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise SessionEngineError(f"Unknown risk profile: {risk_profile_name}")

    snap = await _get_latest_snapshot(db)
    now = _now_utc()
    if snap is None or (now - snap.reported_at) > timedelta(seconds=60):
        raise SessionEngineError(
            "MT5 bridge is offline or stale (> 60s). Start MetaTrader 5 & the MT5 bridge first."
        )

    margin_mode_raw = (snap.margin_mode or "").strip().lower()
    if margin_mode_raw != "hedging":
        raise SessionEngineError(
            f"Unsupported MT5 margin mode '{snap.margin_mode}'. Only verified hedging MT5 accounts are allowed."
        )

    if is_demo_only_enforced() and (snap.trade_mode or "").strip().lower() != "demo":
        raise SessionEngineError(
            f"Demo-only mode is enforced (connected MT5 account is '{snap.trade_mode}'). "
            "Real-money execution is disabled."
        )

    if Decimal(snap.balance) < budget_amount:
        raise SessionEngineError(
            f"Session budget ({budget_amount:.2f} {snap.currency}) exceeds MT5 account balance ({Decimal(snap.balance):.2f} {snap.currency})."
        )

    # Check platform-wide kill flags
    plat_kills = (
        await db.execute(
            select(KillFlagRecord).where(
                KillFlagRecord.scope == "platform",
                KillFlagRecord.is_active.is_(True),
            )
        )
    ).scalars().all()
    if plat_kills:
        raise SessionEngineError("Platform kill switch is active. Clear it before starting a session.")

    # Foreign position check on Gold (XAUUSD* or GOLD*)
    foreign_xau = [
        p for p in (snap.open_positions or [])
        if _is_gold_symbol(str(p.get("symbol", "")))
    ]
    if foreign_xau:
        raise SessionEngineError(
            f"Found {len(foreign_xau)} existing open XAUUSD position(s) on MT5. Close foreign positions before starting a new session."
        )

    # Verify latest quote is fresh
    latest_quote = (
        await db.execute(
            select(MarketQuoteRecord)
            .where(MarketQuoteRecord.instrument == "XAUUSD", MarketQuoteRecord.source == "mt5")
            .order_by(desc(MarketQuoteRecord.timestamp))
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest_quote is None or (now - latest_quote.timestamp) > timedelta(seconds=30):
        raise SessionEngineError("MT5 XAUUSD quotes are not fresh. Wait for live ticks before starting.")

    acct = await _upsert_mt5_account_from_snapshot(db, snap)

    # P0 Persistent Cross-Session Daily Account Loss Cap (row-locked per mt5_account_id & trading_day)
    try:
        daily_risk = await evaluate_and_persist_daily_risk(
            db, acct=acct, snap=snap, now_utc=now, persist=True
        )
    except DailyRiskError as exc:
        await db.rollback()
        raise SessionEngineError(str(exc)) from exc
    if daily_risk.is_locked:
        await db.commit()  # Persist lock latch before refusing session start
        raise SessionEngineError(
            daily_risk.lock_reason
            or f"Daily account loss limit reached. Next reset: {daily_risk.next_reset_utc.isoformat()}."
        )
    if not daily_risk.reconciliation_ok:
        await db.rollback()
        raise SessionEngineError(
            daily_risk.reconciliation_error
            or "Cannot verify cross-session daily P&L reconciliation (fail closed)."
        )

    magic_number = int(now.timestamp()) % 900_000_000 + 100_000

    scheduled_start = now
    scheduled_end = now + timedelta(minutes=duration_minutes)

    config_snapshot = {
        "mode": "mode2_platform_managed",
        "strategy_mode": strat_key,
        "instrument": "XAUUSD",
        "end_policy": "close_all",
        "budget_amount": str(budget_amount),
        "budget_currency": acct.currency,
        "duration_minutes": duration_minutes,
        "risk_profile": {
            "id": profile.id,
            "name": profile.name,
            "version": profile.version,
            "risk_per_trade_fraction": str(profile.risk_per_trade_fraction),
            "max_session_loss_fraction": str(profile.max_session_loss_fraction),
            "max_trades_per_session": profile.max_trades_per_session,
            "max_concurrent_positions": profile.max_concurrent_positions,
            "max_slippage_points": str(profile.max_slippage_points),
            "cooldown_seconds": profile.cooldown_seconds,
        },
        "mt5_login": acct.login,
        "mt5_server": acct.server,
        "mt5_trade_mode": acct.trade_mode,
        "mt5_margin_mode": acct.margin_mode,
    }

    session_rec = TradingSessionV1Record(
        mt5_account_id=acct.id,
        mode="mode2_platform_managed",
        instrument="XAUUSD",
        strategy_version_id=None,
        risk_profile_id=profile.id,
        scheduled_start_at=scheduled_start,
        scheduled_end_at=scheduled_end,
        late_start_tolerance_sec=300,
        budget_amount=budget_amount,
        budget_currency=acct.currency,
        state="RUNNING",
        end_policy="close_all",
        grace_period_sec=0,
        config_snapshot=config_snapshot,
        magic_number=magic_number,
        consent_recorded_at=now,
        consent_text_version=CONSENT_TEXT_VERSION,
        consent_actor=actor,
    )
    db.add(session_rec)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise SessionEngineError(
            "An active session already reserves this MT5 account. Stop or complete it first."
        ) from exc

    db.add(
        KillFlagRecord(
            scope="session",
            session_id=session_rec.id,
            kind="stop_bot",
            is_active=False,
        )
    )
    db.add(
        KillFlagRecord(
            scope="session",
            session_id=session_rec.id,
            kind="emergency_stop",
            is_active=False,
        )
    )
    db.add(
        SessionTransitionRecord(
            session_id=session_rec.id,
            from_state="CONFIGURED",
            to_state="RUNNING",
            reason=f"Client started Mode 2 session ({profile.name}, budget {budget_amount} {acct.currency}, {duration_minutes}m).",
            actor=actor,
            occurred_at=now,
        )
    )
    await db.commit()

    # Run one immediate tick so the client sees live evaluation right away
    await tick_auto_trading_sessions(db)
    return await get_auto_trading_state(db)


async def _enqueue_close_intents_for_session(
    db: AsyncSession,
    session_rec: TradingSessionV1Record,
    mt5_positions: list[dict[str, Any]],
    *,
    reason: str,
    actor: str,
) -> int:
    now = _now_utc()
    existing_close_intents = (
        await db.execute(
            select(OrderIntentRecord).where(
                OrderIntentRecord.session_id == session_rec.id,
                OrderIntentRecord.kind == "close",
                OrderIntentRecord.status.in_(IN_FLIGHT_INTENT_STATUSES),
            )
        )
    ).scalars().all()
    already_closing_tickets = {
        int(i.request_snapshot.get("position_ticket", 0))
        for i in existing_close_intents
        if isinstance(i.request_snapshot, dict)
    }

    created = 0
    for pos in mt5_positions:
        ticket = int(pos.get("ticket", 0))
        if ticket <= 0 or ticket in already_closing_tickets:
            continue
        pos_side = str(pos.get("side") or pos.get("type") or "BUY").upper()
        close_side = "SELL" if pos_side == "BUY" else "BUY"
        volume = str(pos.get("volume", "0.01"))
        symbol = str(pos.get("symbol", "XAUUSD"))

        intent = OrderIntentRecord(
            session_id=session_rec.id,
            mt5_account_id=session_rec.mt5_account_id,
            kind="close",
            status="INTENT_RECORDED",
            expires_at=now + timedelta(seconds=60),
            idempotency_key=f"close-{session_rec.id}-{ticket}-{uuid.uuid4().hex[:8]}",
            mt5_position_id=ticket,
            request_snapshot={
                "symbol": symbol,
                "position_ticket": ticket,
                "close_side": close_side,
                "volume": volume,
                "magic_number": session_rec.magic_number,
                "reason": reason,
            },
        )
        db.add(intent)
        await db.flush()
        db.add(
            IntentTransitionRecord(
                intent_id=intent.id,
                from_status=None,
                to_status="INTENT_RECORDED",
                actor=actor,
                reason=reason,
            )
        )
        created += 1
    return created


async def stop_mode2_session(
    db: AsyncSession,
    *,
    session_id: int,
    emergency: bool,
    actor: str = "client",
) -> dict[str, Any]:
    """Row-locked Stop Bot or Emergency Stop: blocks new opens and queues real MT5 closes."""
    now = _now_utc()
    session_rec = (
        await db.execute(
            select(TradingSessionV1Record)
            .where(TradingSessionV1Record.id == session_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if session_rec is None:
        raise SessionEngineError(f"Session #{session_id} not found.")

    flag_kind = "emergency_stop" if emergency else "stop_bot"
    flag = (
        await db.execute(
            select(KillFlagRecord)
            .where(
                KillFlagRecord.scope == "session",
                KillFlagRecord.session_id == session_rec.id,
                KillFlagRecord.kind == flag_kind,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    reason = "Emergency Stop requested by client" if emergency else "Stop Bot requested by client"
    if flag is not None:
        flag.is_active = True
        flag.set_by = actor
        flag.reason = reason
        flag.set_at = now

    # Immediately expire any unclaimed INTENT_RECORDED open intents so they cannot execute after stop
    pending_opens = (
        await db.execute(
            select(OrderIntentRecord)
            .where(
                OrderIntentRecord.session_id == session_rec.id,
                OrderIntentRecord.kind == "open",
                OrderIntentRecord.status == "INTENT_RECORDED",
            )
            .with_for_update()
        )
    ).scalars().all()
    for p_intent in pending_opens:
        p_intent.status = "EXPIRED"
        p_intent.updated_at = now
        db.add(
            IntentTransitionRecord(
                intent_id=p_intent.id,
                from_status="INTENT_RECORDED",
                to_status="EXPIRED",
                actor=actor,
                reason=f"Cancelled before MT5 pickup: {reason}",
            )
        )

    acct = (
        await db.execute(
            select(MT5AccountRecord).where(MT5AccountRecord.id == session_rec.mt5_account_id)
        )
    ).scalar_one_or_none()
    snap = await _get_latest_snapshot(
        db,
        login=acct.login if acct else None,
        server=acct.server if acct else None,
    )
    snap_is_fresh = snap is not None and (now - snap.reported_at) <= timedelta(seconds=60)
    session_positions = (
        [
            p for p in (snap.open_positions or [])
            if int(p.get("magic", 0)) == session_rec.magic_number
        ]
        if snap_is_fresh
        else []
    )
    remaining_in_flight = (
        await db.execute(
            select(OrderIntentRecord).where(
                OrderIntentRecord.session_id == session_rec.id,
                OrderIntentRecord.status.in_(("SENDING", "ACCEPTED", "UNKNOWN")),
            )
        )
    ).scalars().all()

    prev_state = session_rec.state
    if session_positions or not snap_is_fresh or remaining_in_flight:
        session_rec.state = "CLOSING"
        session_rec.end_reason = reason
        session_rec.updated_at = now
        if session_positions:
            await _enqueue_close_intents_for_session(
                db, session_rec, session_positions, reason=reason, actor=actor
            )
        detail_parts = []
        if session_positions:
            detail_parts.append(f"queued close for {len(session_positions)} open MT5 position(s)")
        if not snap_is_fresh:
            detail_parts.append("MT5 snapshot offline/stale — waiting for broker reconciliation before completing")
        if remaining_in_flight:
            detail_parts.append(f"{len(remaining_in_flight)} in-flight intent(s) pending reconciliation")
        db.add(
            SessionTransitionRecord(
                session_id=session_rec.id,
                from_state=prev_state,
                to_state="CLOSING",
                reason=f"{reason}; {'; '.join(detail_parts)}.",
                actor=actor,
                occurred_at=now,
            )
        )
    else:
        session_rec.state = "COMPLETED"
        session_rec.end_reason = reason
        session_rec.updated_at = now
        db.add(
            SessionTransitionRecord(
                session_id=session_rec.id,
                from_state=prev_state,
                to_state="COMPLETED",
                reason=f"{reason}; 0 open MT5 positions verified on fresh snapshot.",
                actor=actor,
                occurred_at=now,
            )
        )

    await db.commit()
    return await get_auto_trading_state(db)


async def tick_auto_trading_sessions(db: AsyncSession) -> None:
    """Autonomous background loop tick: expire stale intents, manage closes, or open valid trades."""
    now = _now_utc()

    # 1. Expire stale INTENT_RECORDED rows so old intents are never sent
    stale_intents = (
        await db.execute(
            select(OrderIntentRecord).where(
                OrderIntentRecord.status == "INTENT_RECORDED",
                OrderIntentRecord.expires_at <= now,
            )
        )
    ).scalars().all()
    for intent in stale_intents:
        intent.status = "EXPIRED"
        intent.updated_at = now
        db.add(
            IntentTransitionRecord(
                intent_id=intent.id,
                from_status="INTENT_RECORDED",
                to_status="EXPIRED",
                actor="session_engine",
                reason="Intent expired before MT5 pickup.",
            )
        )
    if stale_intents:
        await db.commit()

    session_rec = await _get_active_session(db)
    if session_rec is None or session_rec.state not in ("RUNNING", "CLOSING"):
        return

    acct = (
        await db.execute(
            select(MT5AccountRecord).where(MT5AccountRecord.id == session_rec.mt5_account_id)
        )
    ).scalar_one_or_none()
    snap = await _get_latest_snapshot(
        db,
        login=acct.login if acct else None,
        server=acct.server if acct else None,
    )
    if snap is None or (now - snap.reported_at) > timedelta(seconds=60):
        return

    session_positions = [
        p for p in (snap.open_positions or [])
        if int(p.get("magic", 0)) == session_rec.magic_number
    ]
    open_ticket_set = {int(p.get("ticket", 0)) for p in session_positions if int(p.get("ticket", 0)) > 0}

    # Realized P&L strictly from broker_deals
    deals = (
        await db.execute(
            select(BrokerDealRecord).where(BrokerDealRecord.session_id == session_rec.id)
        )
    ).scalars().all()
    realized_net = sum(
        (Decimal(d.profit) + Decimal(d.commission) + Decimal(d.swap) + Decimal(d.fee) for d in deals),
        Decimal("0"),
    )
    floating_pnl = sum(
        (_to_dec(p.get("profit"), "0") + _to_dec(p.get("swap"), "0") for p in session_positions),
        Decimal("0"),
    )
    net_pnl = realized_net + floating_pnl

    profile = (
        await db.execute(
            select(RiskProfileRecord).where(RiskProfileRecord.id == session_rec.risk_profile_id)
        )
    ).scalar_one()
    max_loss_amount = Decimal(session_rec.budget_amount) * Decimal(profile.max_session_loss_fraction)

    # Reconcile stale SENDING / ACCEPTED / UNKNOWN intents against live MT5 positions & deals
    in_flight = (
        await db.execute(
            select(OrderIntentRecord).where(
                OrderIntentRecord.session_id == session_rec.id,
                OrderIntentRecord.status.in_(IN_FLIGHT_INTENT_STATUSES),
            )
        )
    ).scalars().all()

    reconciled_any = False
    stale_cutoff = now - timedelta(seconds=STALE_IN_FLIGHT_SECONDS)
    deal_order_tickets = {int(d.order_ticket) for d in deals if d.order_ticket}
    deal_pos_ids = {int(d.mt5_position_id) for d in deals if d.mt5_position_id}

    for intent in list(in_flight):
        if intent.status not in ("SENDING", "ACCEPTED", "UNKNOWN"):
            continue
        if intent.updated_at > stale_cutoff:
            continue
        prev_st = intent.status
        if intent.kind == "close":
            target_ticket = int(
                (intent.request_snapshot or {}).get("position_ticket") or intent.mt5_position_id or 0
            )
            if target_ticket > 0 and target_ticket not in open_ticket_set:
                intent.status = "POSITION_RECONCILED"
                reason_txt = f"Reconciled stale {prev_st} close intent: ticket #{target_ticket} confirmed closed on MT5."
            else:
                intent.status = "EXPIRED"
                reason_txt = f"Stale {prev_st} close intent expired after {STALE_IN_FLIGHT_SECONDS}s while ticket #{target_ticket} remains open."
        else:
            matched_broker = (
                (intent.mt5_position_id is not None and intent.mt5_position_id in open_ticket_set)
                or (intent.mt5_position_id is not None and intent.mt5_position_id in deal_pos_ids)
                or (intent.mt5_order_ticket is not None and intent.mt5_order_ticket in deal_order_tickets)
            )
            if matched_broker:
                intent.status = "POSITION_RECONCILED"
                reason_txt = f"Reconciled stale {prev_st} open intent against confirmed MT5 position/deal."
            elif now > intent.expires_at:
                intent.status = "EXPIRED"
                reason_txt = f"Stale {prev_st} open intent expired after {STALE_IN_FLIGHT_SECONDS}s with no matching MT5 position/deal (no blind retry)."
            else:
                continue

        intent.updated_at = now
        db.add(
            IntentTransitionRecord(
                intent_id=intent.id,
                from_status=prev_st,
                to_status=intent.status,
                actor="session_engine",
                reason=reason_txt,
            )
        )
        reconciled_any = True

    if reconciled_any:
        await db.commit()
        in_flight = (
            await db.execute(
                select(OrderIntentRecord).where(
                    OrderIntentRecord.session_id == session_rec.id,
                    OrderIntentRecord.status.in_(IN_FLIGHT_INTENT_STATUSES),
                )
            )
        ).scalars().all()

    # Handle CLOSING completion (with bounded close retry escalation to CLOSE_FAILED)
    if session_rec.state == "CLOSING":
        if session_positions:
            prior_failed_closes = (
                await db.execute(
                    select(OrderIntentRecord).where(
                        OrderIntentRecord.session_id == session_rec.id,
                        OrderIntentRecord.kind == "close",
                        OrderIntentRecord.status.in_(("REJECTED", "EXPIRED")),
                    )
                )
            ).scalars().all()
            failed_by_ticket: dict[int, int] = {}
            for fc in prior_failed_closes:
                t = int((fc.request_snapshot or {}).get("position_ticket") or fc.mt5_position_id or 0)
                if t > 0:
                    failed_by_ticket[t] = failed_by_ticket.get(t, 0) + 1
            exhausted = [
                p for p in session_positions
                if failed_by_ticket.get(int(p.get("ticket", 0)), 0) >= MAX_CLOSE_ATTEMPTS_PER_TICKET
            ]
            if exhausted:
                session_rec.state = "CLOSE_FAILED"
                session_rec.end_reason = (
                    f"Close failed after {MAX_CLOSE_ATTEMPTS_PER_TICKET} attempts for "
                    f"{len(exhausted)} open MT5 position(s). Manual MT5 intervention required."
                )
                session_rec.updated_at = now
                db.add(
                    SessionTransitionRecord(
                        session_id=session_rec.id,
                        from_state="CLOSING",
                        to_state="CLOSE_FAILED",
                        reason=session_rec.end_reason,
                        actor="session_engine",
                        occurred_at=now,
                    )
                )
                await db.commit()
                return

            await _enqueue_close_intents_for_session(
                db,
                session_rec,
                session_positions,
                reason=session_rec.end_reason or "Session closing",
                actor="session_engine",
            )
            await db.commit()
        elif not in_flight:
            session_rec.state = "COMPLETED"
            session_rec.updated_at = now
            db.add(
                SessionTransitionRecord(
                    session_id=session_rec.id,
                    from_state="CLOSING",
                    to_state="COMPLETED",
                    reason="All session MT5 positions verified closed.",
                    actor="session_engine",
                    occurred_at=now,
                )
            )
            await db.commit()
        return

    # Verify broker-side SL protection on every open session position
    unprotected_positions = [
        p for p in session_positions
        if _to_dec(p.get("sl"), "0") <= Decimal("0")
    ]
    if unprotected_positions:
        sl_reason = (
            f"Unprotected MT5 position detected ({len(unprotected_positions)} position(s) missing broker-side SL). "
            "Emergency-closing session positions."
        )
        session_rec.state = "CLOSING"
        session_rec.end_reason = sl_reason
        session_rec.updated_at = now
        await _enqueue_close_intents_for_session(
            db, session_rec, session_positions, reason=sl_reason, actor="session_engine"
        )
        db.add(
            SessionTransitionRecord(
                session_id=session_rec.id,
                from_state="RUNNING",
                to_state="CLOSING",
                reason=sl_reason,
                actor="session_engine",
                occurred_at=now,
            )
        )
        await db.commit()
        return

    # P0 Cross-Session Daily Account Loss Cap check (blocks entries & closes positions if locked)
    daily_risk_eval: DailyRiskEvaluation | None = None
    if acct is not None:
        try:
            daily_risk_eval = await evaluate_and_persist_daily_risk(
                db, acct=acct, snap=snap, now_utc=now, persist=True
            )
        except DailyRiskError as exc:
            logger.warning("Daily risk evaluation failed closed for session #%s: %s", session_rec.id, exc)
            daily_risk_eval = None

    # Check end-of-duration, cross-session daily account loss cap, or per-session max loss
    close_trigger: str | None = None
    if now >= session_rec.scheduled_end_at:
        close_trigger = "Session duration reached (end_policy=close_all)."
    elif daily_risk_eval is not None and daily_risk_eval.is_locked:
        close_trigger = daily_risk_eval.lock_reason or "Daily account loss limit reached."
    elif net_pnl <= -max_loss_amount:
        close_trigger = f"Max session loss reached ({net_pnl:.2f} <= -{max_loss_amount:.2f} {session_rec.budget_currency})."

    if close_trigger is not None:
        session_rec.end_reason = close_trigger
        session_rec.updated_at = now
        if session_positions:
            session_rec.state = "CLOSING"
            await _enqueue_close_intents_for_session(
                db, session_rec, session_positions, reason=close_trigger, actor="session_engine"
            )
            db.add(
                SessionTransitionRecord(
                    session_id=session_rec.id,
                    from_state="RUNNING",
                    to_state="CLOSING",
                    reason=close_trigger,
                    actor="session_engine",
                    occurred_at=now,
                )
            )
        else:
            session_rec.state = "COMPLETED"
            db.add(
                SessionTransitionRecord(
                    session_id=session_rec.id,
                    from_state="RUNNING",
                    to_state="COMPLETED",
                    reason=f"{close_trigger} No open positions.",
                    actor="session_engine",
                    occurred_at=now,
                )
            )
        await db.commit()
        return

    strategy_mode = str((session_rec.config_snapshot or {}).get("strategy_mode") or "trend_3tf").lower()

    # Dynamic Fast-Scalp quick profit-take & reversal stop-and-reverse exit
    if strategy_mode == "fast_scalp" and session_positions and not in_flight:
        m1_mgmt = list(
            reversed(
                (
                    await db.execute(
                        select(MarketCandleRecord)
                        .where(
                            MarketCandleRecord.instrument == "XAUUSD",
                            MarketCandleRecord.timeframe == "1m",
                            MarketCandleRecord.source == "mt5",
                            MarketCandleRecord.is_complete.is_(True),
                        )
                        .order_by(desc(MarketCandleRecord.timestamp))
                        .limit(25)
                    )
                ).scalars().all()
            )
        )
        if len(m1_mgmt) >= 15:
            c1 = [Decimal(c.close) for c in m1_mgmt]
            e5_m1 = _ema(c1, 5)
            e13_m1 = _ema(c1, 13)
            if e5_m1 and e13_m1:
                m1_last_c = Decimal(m1_mgmt[-1].close)
                m1_last_o = Decimal(m1_mgmt[-1].open)
                m1_bull_rev = e5_m1[-1] > e13_m1[-1] and m1_last_c > m1_last_o
                m1_bear_rev = e5_m1[-1] < e13_m1[-1] and m1_last_c < m1_last_o

                to_close: list[tuple[dict[str, Any], str]] = []
                for pos in session_positions:
                    side_p = str(pos.get("side") or "BUY").upper()
                    open_p = _to_dec(pos.get("price_open"), "0")
                    curr_p = _to_dec(pos.get("price_current"), "0")
                    if open_p <= 0 or curr_p <= 0:
                        continue
                    fav_move = (curr_p - open_p) if side_p == "BUY" else (open_p - curr_p)

                    # Check position age >= 15s before allowing reversal cut (avoids spread-noise whipsaw)
                    age_ok = True
                    t_raw = pos.get("time_utc")
                    if t_raw:
                        try:
                            opened_dt = datetime.fromisoformat(str(t_raw).replace("Z", "+00:00"))
                            age_ok = (now - opened_dt) >= timedelta(seconds=15)
                        except ValueError:
                            pass

                    # Dynamic reversal cut only (do NOT cut winners early — let 2:1 TP / +1R BE trail work)
                    if age_ok and fav_move <= Decimal("-0.80"):
                        reversed_against = m1_bear_rev if side_p == "BUY" else m1_bull_rev
                        if reversed_against:
                            inv_side = "SELL" if side_p == "BUY" else "BUY"
                            to_close.append(
                                (
                                    pos,
                                    f"Fast Scalp reversal cut ({fav_move:.2f}/oz): M1 flipped {inv_side}.",
                                )
                            )

                if to_close:
                    for pos_item, close_rsn in to_close:
                        await _enqueue_close_intents_for_session(
                            db, session_rec, [pos_item], reason=close_rsn, actor="session_engine"
                        )
                    await db.commit()
                    return

    # Exit Design 1 management for open positions (pre-rollover flat, 60m time stop, +1R Net-BE)
    if session_positions and not in_flight:
        _spec_be, _tick_be = _extract_symbol_spec(snap)
        be_created = 0
        d1_closes: list[tuple[dict[str, Any], str]] = []
        for pos in session_positions:
            ticket = int(pos.get("ticket", 0))
            if ticket <= 0:
                continue
            side_p = str(pos.get("side") or "BUY").upper()
            open_p = _to_dec(pos.get("price_open"), "0")
            curr_p = _to_dec(pos.get("price_current"), "0")
            sl_p = _to_dec(pos.get("sl"), "0")
            tp_p = _to_dec(pos.get("tp"), "0")
            if open_p <= 0 or curr_p <= 0 or sl_p <= 0:
                continue

            target_step: tuple[str, Decimal, str] | None = None

            if strategy_mode == "fast_scalp":
                fav_move = (curr_p - open_p) if side_p == "BUY" else (open_p - curr_p)
                r_dist = abs(open_p - sl_p)
                if r_dist > 0 and fav_move >= r_dist:
                    lock_sl = _quantize_price(
                        open_p + Decimal("0.20") if side_p == "BUY" else open_p - Decimal("0.20"),
                        _tick_be,
                    )
                    improves = (lock_sl > sl_p) if side_p == "BUY" else (lock_sl < sl_p)
                    if improves:
                        target_step = (
                            f"scalp-be-{session_rec.id}-{ticket}",
                            lock_sl,
                            f"Fast Scalp +1R reached ({curr_p:.2f}); moving SL to breakeven {lock_sl:.2f} (+$0.20).",
                        )
            else:
                # Look up frozen initial_stop_distance from original open intent (fallback to SL distance)
                orig_open = (
                    await db.execute(
                        select(OrderIntentRecord)
                        .where(
                            OrderIntentRecord.session_id == session_rec.id,
                            OrderIntentRecord.kind == "open",
                            OrderIntentRecord.mt5_position_id == ticket,
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                init_r: Decimal | None = None
                if orig_open is not None and isinstance(orig_open.request_snapshot, dict):
                    raw_r = orig_open.request_snapshot.get("initial_stop_distance")
                    if raw_r is not None:
                        init_r = _to_dec(raw_r, "0")

                ex_dec = evaluate_exit_design1(
                    pos=pos,
                    now_utc=now,
                    tick_size=_tick_be,
                    initial_stop_dist=init_r,
                )
                if ex_dec["action"] == "CLOSE":
                    d1_closes.append((pos, ex_dec["reason"]))
                    continue

                if strategy_mode == "adaptive_ai":
                    # 3-stage dynamic profit-lock trailing stop so winners don't reverse into full losses:
                    #   +0.45R -> Net Breakeven (+$0.25)
                    #   +0.85R -> Lock +0.40R profit
                    #   +1.25R -> Lock +0.80R profit
                    eff_r = init_r if (init_r is not None and init_r > 0) else abs(open_p - sl_p)
                    fav_move = (curr_p - open_p) if side_p == "BUY" else (open_p - curr_p)
                    if eff_r > 0:
                        be_trigger = max(min(eff_r * Decimal("0.35"), Decimal("1.40")), Decimal("1.20"))
                        stage_spec: tuple[str, Decimal, str] | None = None
                        if fav_move >= eff_r * Decimal("1.25"):
                            lock_off = eff_r * Decimal("0.80")
                            stage_spec = ("s3", lock_off, f"Adaptive AI +1.25R reached ({curr_p:.2f}); locking +0.80R profit.")
                        elif fav_move >= eff_r * Decimal("0.85"):
                            lock_off = eff_r * Decimal("0.40")
                            stage_spec = ("s2", lock_off, f"Adaptive AI +0.85R reached ({curr_p:.2f}); locking +0.40R profit.")
                        elif fav_move >= be_trigger:
                            lock_off = Decimal("0.20")
                            stage_spec = ("s1", lock_off, f"Adaptive AI +{fav_move:.2f}/oz reached ({curr_p:.2f}); protecting trade at Net Breakeven (+$0.20).")
                        if stage_spec is not None:
                            stage_tag, lock_off, stage_reason = stage_spec
                            cand_sl = _quantize_price(
                                open_p + lock_off if side_p == "BUY" else open_p - lock_off,
                                _tick_be,
                            )
                            improves = (cand_sl > sl_p) if side_p == "BUY" else (cand_sl < sl_p)
                            if improves:
                                target_step = (
                                    f"ai-trail-{stage_tag}-{session_rec.id}-{ticket}",
                                    cand_sl,
                                    stage_reason,
                                )
                elif ex_dec["action"] == "MODIFY_SL":
                    target_step = (
                        f"be-sl-{session_rec.id}-{ticket}",
                        ex_dec["new_sl"],
                        ex_dec["reason"],
                    )

            if target_step is None:
                continue

            idem_be, new_sl, lock_reason = target_step
            already_be = (
                await db.execute(
                    select(OrderIntentRecord.id).where(OrderIntentRecord.idempotency_key == idem_be)
                )
            ).scalar_one_or_none()
            if already_be is not None:
                continue

            be_intent = OrderIntentRecord(
                session_id=session_rec.id,
                mt5_account_id=session_rec.mt5_account_id,
                kind="modify_sl",
                status="INTENT_RECORDED",
                expires_at=now + timedelta(seconds=30),
                idempotency_key=idem_be,
                mt5_position_id=ticket,
                request_snapshot={
                    "symbol": str(pos.get("symbol", "XAUUSD")),
                    "position_ticket": ticket,
                    "new_sl": str(new_sl),
                    "new_tp": str(tp_p),
                    "magic_number": session_rec.magic_number,
                    "reason": lock_reason,
                },
            )
            db.add(be_intent)
            await db.flush()
            db.add(
                IntentTransitionRecord(
                    intent_id=be_intent.id,
                    from_status=None,
                    to_status="INTENT_RECORDED",
                    actor="session_engine",
                    reason=lock_reason,
                )
            )
            be_created += 1

        if d1_closes:
            for pos_item, close_rsn in d1_closes:
                await _enqueue_close_intents_for_session(
                    db, session_rec, [pos_item], reason=close_rsn, actor="session_engine"
                )
            await db.commit()
            return
        if be_created:
            await db.commit()
            return

    # Fail closed on new entries if daily account P&L could not be reliably reconciled
    if daily_risk_eval is None or not daily_risk_eval.reconciliation_ok or daily_risk_eval.is_locked:
        return

    # Strict engine-level single-position cap (max_concurrent_positions = 1 enforced regardless of profile)
    if strategy_mode == "fast_scalp" and not is_fast_scalp_enabled():
        return
    effective_max_concurrent = min(profile.max_concurrent_positions, ENGINE_MAX_CONCURRENT_POSITIONS)
    if len(session_positions) >= effective_max_concurrent or in_flight:
        return

    # Check trade count & cooldown
    open_intents = (
        await db.execute(
            select(OrderIntentRecord)
            .where(
                OrderIntentRecord.session_id == session_rec.id,
                OrderIntentRecord.kind == "open",
                OrderIntentRecord.status.in_(("FILLED", "PARTIAL", "POSITION_RECONCILED", "CLOSED")),
            )
            .order_by(desc(OrderIntentRecord.created_at))
        )
    ).scalars().all()
    max_trades_cap = max(profile.max_trades_per_session, 60) if strategy_mode == "fast_scalp" else profile.max_trades_per_session
    cooldown_sec = 4 if strategy_mode == "fast_scalp" else profile.cooldown_seconds
    if len(open_intents) >= max_trades_cap:
        return
    if open_intents and (now - open_intents[0].created_at) < timedelta(seconds=cooldown_sec):
        return

    # 3-consecutive-loss chop pause guard for Fast Scalp (pause 5m after 3 consecutive losing exits)
    if strategy_mode == "fast_scalp":
        closed_deals = sorted(
            [d for d in deals if d.entry_type == "OUT"],
            key=lambda d: d.broker_timestamp,
            reverse=True,
        )
        if len(closed_deals) >= 3:
            last3 = closed_deals[:3]
            if all((Decimal(d.profit) + Decimal(d.commission) + Decimal(d.swap) + Decimal(d.fee)) < Decimal("0") for d in last3):
                if (now - last3[0].broker_timestamp) < timedelta(minutes=5):
                    logger.info("Session #%s Fast Scalp chop pause active (3 consecutive losses).", session_rec.id)
                    return

    # Post-close cooldowns:
    #  - After ANY closed trade (including trailing-stop win): wait 3 minutes before opening again
    #  - After ANY losing exit: wait 10 minutes before any new trade (and 15m before same-direction re-entry)
    closed_deals_sorted = sorted(
        [d for d in deals if d.entry_type == "OUT"],
        key=lambda d: d.broker_timestamp,
        reverse=True,
    )
    if strategy_mode != "fast_scalp" and closed_deals_sorted:
        since_last_close = now - closed_deals_sorted[0].broker_timestamp
        if since_last_close < timedelta(minutes=3):
            logger.info(
                "Session #%s post-close cooldown active (%ds / 180s since last exit).",
                session_rec.id,
                int(since_last_close.total_seconds()),
            )
            return
    last_loss_deal = next(
        (
            d for d in closed_deals_sorted
            if (Decimal(d.profit) + Decimal(d.commission) + Decimal(d.swap) + Decimal(d.fee)) < Decimal("0")
        ),
        None,
    )
    if strategy_mode != "fast_scalp" and last_loss_deal is not None:
        since_loss = now - last_loss_deal.broker_timestamp
        if since_loss < timedelta(minutes=10):
            logger.info(
                "Session #%s post-loss cooldown active (%ds / 600s since last losing exit).",
                session_rec.id,
                int(since_loss.total_seconds()),
            )
            return

    # Single canonical market data loader + fail-closed evaluator (identical to UI preview)
    market_inputs = await _load_strategy_market_inputs(db)
    spec, tick_size = _extract_symbol_spec(snap)
    signal = evaluate_session_signal(
        strategy_mode=strategy_mode,
        inputs=market_inputs,
        now_utc=now,
        tick_size=tick_size,
    )
    if signal["action"] not in ("BUY", "SELL"):
        if signal["action"] == "UNAVAILABLE":
            logger.info("Session #%s signal unavailable: %s", session_rec.id, signal["reason"])
        return

    # Prevent same-direction revenge re-entry for 15 minutes after a stop-out
    if strategy_mode != "fast_scalp" and last_loss_deal is not None:
        stopped_position_side = "BUY" if str(last_loss_deal.side).upper() == "SELL" else "SELL"
        if signal["action"] == stopped_position_side and (now - last_loss_deal.broker_timestamp) < timedelta(minutes=15):
            logger.info(
                "Session #%s same-direction post-loss guard blocked %s re-entry (< 15m after stopped %s).",
                session_rec.id,
                signal["action"],
                stopped_position_side,
            )
            return

    m1_rows = market_inputs["m1"]
    m5_rows = market_inputs["m5"]

    # Size position strictly using pure Decimal position_sizer against remaining session budget
    remaining_budget = Decimal(session_rec.budget_amount) + net_pnl
    if remaining_budget <= Decimal("0"):
        return

    try:
        size_res = calculate_position_size(
            specification=spec,
            side=TradeSide.BUY if signal["action"] == "BUY" else TradeSide.SELL,
            account_currency=session_rec.budget_currency,
            equity=remaining_budget,
            risk_fraction=Decimal(profile.risk_per_trade_fraction),
            entry_price=signal["entry_price"],
            stop_loss=signal["stop_loss"],
            quote_to_account_rate=Decimal("1"),
            estimated_entry_cost_per_lot=Decimal("7"),  # conservative $7/lot commission allowance
        )
    except RiskCalculationError as exc:
        logger.info("Session #%s signal skipped by risk sizer: %s", session_rec.id, exc)
        return

    # Row-lock kill_flags (platform + session) in the same transaction before recording open intent
    locked_flags = (
        await db.execute(
            select(KillFlagRecord)
            .where(
                (KillFlagRecord.scope == "platform")
                | (
                    (KillFlagRecord.scope == "session")
                    & (KillFlagRecord.session_id == session_rec.id)
                )
            )
            .with_for_update()
        )
    ).scalars().all()
    if any(f.is_active for f in locked_flags):
        await db.rollback()
        return

    candle_idem_tag = (
        f"m1-{m1_rows[-1].id}"
        if strategy_mode in ("fast_scalp", "adaptive_ai") and m1_rows
        else f"m5-{m5_rows[-1].id}"
    )
    intent = OrderIntentRecord(
        session_id=session_rec.id,
        mt5_account_id=session_rec.mt5_account_id,
        kind="open",
        status="INTENT_RECORDED",
        expires_at=now + timedelta(seconds=20),
        idempotency_key=f"open-{session_rec.id}-{candle_idem_tag}-{signal['action']}",
        request_snapshot={
            "symbol": "XAUUSD",
            "side": signal["action"],
            "volume": str(size_res.volume),
            "entry_price_ref": str(signal["entry_price"]),
            "stop_loss": str(signal["stop_loss"]),
            "take_profit": str(signal["take_profit"]),
            "initial_stop_distance": str(signal["stop_distance"]),
            "estimated_risk": str(size_res.estimated_total_risk),
            "max_slippage_points": str(profile.max_slippage_points),
            "magic_number": session_rec.magic_number,
            "regime": signal.get("regime"),
            "selected_strategy": signal.get("selected_strategy"),
            "reason": signal["reason"],
        },
    )
    db.add(intent)
    try:
        await db.flush()
    except IntegrityError:
        # Already created an intent on this candle
        await db.rollback()
        return

    db.add(
        IntentTransitionRecord(
            intent_id=intent.id,
            from_status=None,
            to_status="INTENT_RECORDED",
            actor="session_engine",
            reason=signal["reason"],
        )
    )
    await db.commit()


async def get_auto_trading_state(db: AsyncSession) -> dict[str, Any]:
    """Return real-time MT5 account, quote, active Mode 2 session, real deals, and intents."""
    now = _now_utc()
    snap = await _get_latest_snapshot(db)
    bridge_online = bool(snap and (now - snap.reported_at) <= timedelta(seconds=60))

    latest_quote = (
        await db.execute(
            select(MarketQuoteRecord)
            .where(MarketQuoteRecord.instrument == "XAUUSD", MarketQuoteRecord.source == "mt5")
            .order_by(desc(MarketQuoteRecord.timestamp))
            .limit(1)
        )
    ).scalar_one_or_none()
    quote_fresh = bool(latest_quote and (now - latest_quote.timestamp) <= timedelta(seconds=15))

    profiles = (
        await db.execute(
            select(RiskProfileRecord)
            .where(RiskProfileRecord.is_active.is_(True))
            .order_by(RiskProfileRecord.id)
        )
    ).scalars().all()

    active = await _get_active_session(db)
    active_payload: dict[str, Any] | None = None

    if active is not None:
        profile = next((p for p in profiles if p.id == active.risk_profile_id), None)
        session_positions = [
            p for p in (snap.open_positions or [] if snap else [])
            if int(p.get("magic", 0)) == active.magic_number
        ]
        deals = (
            await db.execute(
                select(BrokerDealRecord)
                .where(BrokerDealRecord.session_id == active.id)
                .order_by(desc(BrokerDealRecord.broker_timestamp))
                .limit(50)
            )
        ).scalars().all()
        intents = (
            await db.execute(
                select(OrderIntentRecord)
                .where(OrderIntentRecord.session_id == active.id)
                .order_by(desc(OrderIntentRecord.created_at))
                .limit(30)
            )
        ).scalars().all()

        realized_pnl = sum(
            (Decimal(d.profit) + Decimal(d.commission) + Decimal(d.swap) + Decimal(d.fee) for d in deals),
            Decimal("0"),
        )
        floating_pnl = sum(
            (_to_dec(p.get("profit"), "0") + _to_dec(p.get("swap"), "0") for p in session_positions),
            Decimal("0"),
        )
        net_pnl = realized_pnl + floating_pnl
        budget = Decimal(active.budget_amount)
        remaining_budget = budget + net_pnl
        max_loss_amt = budget * (Decimal(profile.max_session_loss_fraction) if profile else Decimal("0.03"))
        secs_remaining = max(0, int((active.scheduled_end_at - now).total_seconds()))

        # Live signal preview uses the EXACT same loader & fail-closed evaluator as tick_auto_trading_sessions
        _spec, _tick = _extract_symbol_spec(snap)
        _active_strat = str((active.config_snapshot or {}).get("strategy_mode") or "trend_3tf").lower()
        _ui_inputs = await _load_strategy_market_inputs(db)
        _sig = evaluate_session_signal(
            strategy_mode=_active_strat,
            inputs=_ui_inputs,
            now_utc=now,
            tick_size=_tick,
        )
        live_eval_summary: dict[str, Any] = {
            "action": _sig["action"],
            "reason": _sig["reason"],
            "regime": _sig.get("regime"),
            "selected_strategy": _sig.get("selected_strategy"),
            "confidence": _sig.get("confidence"),
        }

        active_payload = {
            "id": active.id,
            "state": active.state,
            "mode": active.mode,
            "strategy_mode": str((active.config_snapshot or {}).get("strategy_mode") or "trend_3tf"),
            "instrument": active.instrument,
            "magic_number": active.magic_number,
            "risk_profile": profile.name if profile else "balanced",
            "budget_amount": float(budget),
            "budget_currency": active.budget_currency,
            "remaining_budget": round(float(remaining_budget), 2),
            "realized_pnl": round(float(realized_pnl), 2),
            "floating_pnl": round(float(floating_pnl), 2),
            "net_pnl": round(float(net_pnl), 2),
            "net_pnl_pct": round(float((net_pnl / budget) * Decimal("100")), 2) if budget > 0 else 0.0,
            "estimated_max_loss": round(float(max_loss_amt), 2),
            "scheduled_start_at": active.scheduled_start_at.isoformat(),
            "scheduled_end_at": active.scheduled_end_at.isoformat(),
            "seconds_remaining": secs_remaining,
            "end_policy": active.end_policy,
            "end_reason": active.end_reason,
            "live_evaluation": live_eval_summary,
            "open_positions": session_positions,
            "recent_intents": [
                {
                    "id": i.id,
                    "kind": i.kind,
                    "status": i.status,
                    "mt5_order_ticket": i.mt5_order_ticket,
                    "mt5_position_id": i.mt5_position_id,
                    "mt5_retcode": i.mt5_retcode,
                    "snapshot": i.request_snapshot,
                    "created_at": i.created_at.isoformat(),
                }
                for i in intents
            ],
            "recent_deals": [
                {
                    "id": d.id,
                    "deal_ticket": d.deal_ticket,
                    "entry_type": d.entry_type,
                    "side": d.side,
                    "volume": float(d.volume),
                    "price": float(d.price),
                    "profit": float(d.profit),
                    "commission": float(d.commission),
                    "swap": float(d.swap),
                    "net": round(float(d.profit + d.commission + d.swap + d.fee), 2),
                    "broker_timestamp": d.broker_timestamp.isoformat(),
                }
                for d in deals
            ],
        }

    recent_sessions = (
        await db.execute(
            select(TradingSessionV1Record)
            .order_by(desc(TradingSessionV1Record.id))
            .limit(10)
        )
    ).scalars().all()

    all_recent_intents = (
        await db.execute(
            select(OrderIntentRecord)
            .order_by(desc(OrderIntentRecord.created_at))
            .limit(30)
        )
    ).scalars().all()

    all_recent_deals = (
        await db.execute(
            select(BrokerDealRecord)
            .order_by(desc(BrokerDealRecord.broker_timestamp))
            .limit(50)
        )
    ).scalars().all()

    # P0 Account-level daily risk telemetry for customer UI (read-only)
    daily_risk_payload: dict[str, Any] | None = None
    if snap is not None:
        snap_acct = (
            await db.execute(
                select(MT5AccountRecord).where(
                    MT5AccountRecord.login == snap.login,
                    MT5AccountRecord.server == snap.server,
                )
            )
        ).scalar_one_or_none()
        if snap_acct is not None:
            try:
                dr = await evaluate_and_persist_daily_risk(
                    db, acct=snap_acct, snap=snap, now_utc=now, persist=False
                )
                daily_risk_payload = dr.to_api_dict()
            except DailyRiskError as exc:
                logger.debug("Daily risk UI read skipped: %s", exc)

    return {
        "server_time_utc": now.isoformat(),
        "demo_only": is_demo_only_enforced(),
        "experimental_fast_scalp_enabled": is_fast_scalp_enabled(),
        "daily_risk": daily_risk_payload,
        "news_blackout": check_news_blackout(now).to_api_dict(),
        "mt5_account": (
            {
                "bridge_online": bridge_online,
                "login": snap.login,
                "server": snap.server,
                "trade_mode": snap.trade_mode,
                "margin_mode": snap.margin_mode,
                "currency": snap.currency,
                "leverage": snap.leverage,
                "balance": float(snap.balance),
                "equity": float(snap.equity),
                "margin_free": float(snap.margin_free),
                "floating_profit": float(snap.profit),
                "open_positions": snap.open_positions or [],
                "reported_at": snap.reported_at.isoformat(),
            }
            if snap is not None
            else None
        ),
        "live_quote": (
            {
                "instrument": latest_quote.instrument,
                "bid": float(latest_quote.bid),
                "ask": float(latest_quote.ask),
                "mid": round(float((latest_quote.bid + latest_quote.ask) / 2), 3),
                "spread": round(float(latest_quote.ask - latest_quote.bid), 3),
                "timestamp": latest_quote.timestamp.isoformat(),
                "fresh": quote_fresh,
            }
            if latest_quote is not None
            else None
        ),
        "risk_profiles": [
            {
                "id": p.id,
                "name": p.name,
                "version": p.version,
                "risk_per_trade_pct": round(float(p.risk_per_trade_fraction) * 100, 2),
                "max_session_loss_pct": round(float(p.max_session_loss_fraction) * 100, 2),
                "max_trades_per_session": p.max_trades_per_session,
                "max_concurrent_positions": p.max_concurrent_positions,
            }
            for p in profiles
        ],
        "active_session": active_payload,
        "recent_sessions": [
            {
                "id": s.id,
                "state": s.state,
                "budget_amount": float(s.budget_amount),
                "budget_currency": s.budget_currency,
                "magic_number": s.magic_number,
                "scheduled_start_at": s.scheduled_start_at.isoformat(),
                "scheduled_end_at": s.scheduled_end_at.isoformat(),
                "end_reason": s.end_reason,
            }
            for s in recent_sessions
        ],
        "recent_intents": [
            {
                "id": i.id,
                "session_id": i.session_id,
                "kind": i.kind,
                "status": i.status,
                "mt5_order_ticket": i.mt5_order_ticket,
                "mt5_position_id": i.mt5_position_id,
                "mt5_retcode": i.mt5_retcode,
                "snapshot": i.request_snapshot,
                "raw_response": i.raw_response_redacted,
                "created_at": i.created_at.isoformat(),
            }
            for i in all_recent_intents
        ],
        "recent_deals": [
            {
                "id": d.id,
                "session_id": d.session_id,
                "deal_ticket": d.deal_ticket,
                "entry_type": d.entry_type,
                "side": d.side,
                "volume": float(d.volume),
                "price": float(d.price),
                "profit": float(d.profit),
                "commission": float(d.commission),
                "swap": float(d.swap),
                "net": round(float(d.profit + d.commission + d.swap + d.fee), 2),
                "broker_timestamp": d.broker_timestamp.isoformat(),
            }
            for d in all_recent_deals
        ],
    }


async def reconcile_active_sessions_on_startup(db: AsyncSession) -> dict[str, Any]:
    """Startup reconciliation by magic_number before autonomous loop begins ticking."""
    now = _now_utc()
    active_sessions = (
        await db.execute(
            select(TradingSessionV1Record).where(TradingSessionV1Record.state.in_(RESERVING_STATES))
        )
    ).scalars().all()
    summary: dict[str, Any] = {
        "checked_at": now.isoformat(),
        "active_sessions": len(active_sessions),
        "reconciled": [],
    }
    for sess in active_sessions:
        acct = (
            await db.execute(
                select(MT5AccountRecord).where(MT5AccountRecord.id == sess.mt5_account_id)
            )
        ).scalar_one_or_none()
        snap = await _get_latest_snapshot(
            db,
            login=acct.login if acct else None,
            server=acct.server if acct else None,
        )
        snap_fresh = snap is not None and (now - snap.reported_at) <= timedelta(seconds=60)
        all_open = list(snap.open_positions or []) if snap_fresh else []
        owned = [p for p in all_open if int(p.get("magic", 0)) == sess.magic_number]
        foreign_gold = [
            p for p in all_open
            if int(p.get("magic", 0)) != sess.magic_number and _is_gold_symbol(str(p.get("symbol", "")))
        ]
        summary["reconciled"].append(
            {
                "session_id": sess.id,
                "state": sess.state,
                "magic_number": sess.magic_number,
                "snapshot_fresh": snap_fresh,
                "owned_positions": len(owned),
                "foreign_gold_positions": len(foreign_gold),
            }
        )
        logger.info(
            "Startup reconciliation: session=#%s state=%s magic=%s snap_fresh=%s owned=%s foreign_gold=%s",
            sess.id,
            sess.state,
            sess.magic_number,
            snap_fresh,
            len(owned),
            len(foreign_gold),
        )
    if active_sessions:
        await tick_auto_trading_sessions(db)
    return summary
