"""Metrics module: Decimal R-unit accounting, calendar-week block bootstrap CI (E3), MDE, DSR (E5)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import math
import random
from statistics import median
from typing import Sequence

from research.strategy_s2.types import TradeRecord

ZERO = Decimal("0")
DEFAULT_SEED = 20261128


@dataclass(frozen=True)
class PerformanceMetrics:
    conditional_label: str
    estimated_risk_per_r_pct: Decimal
    trade_count: int
    wins: int
    losses: int
    scratches: int
    gap_interrupted_count: int
    calendar_close_count: int
    net_expectancy_r: Decimal
    # Primary CI (E3): calendar-week block bootstrap
    block_ci95_low_r: Decimal
    block_ci95_high_r: Decimal
    # Secondary CI (E3): plain trade bootstrap
    ci95_low_r: Decimal
    ci95_high_r: Decimal
    net_profit_factor: Decimal
    max_drawdown_pct: Decimal
    win_rate_pct: Decimal
    avg_win_r: Decimal
    avg_loss_r: Decimal
    avg_win_to_loss: Decimal
    median_stop_points: Decimal
    total_cost_pct_of_gross_r: Decimal | None
    max_single_month_share_pct: Decimal | None
    sharpe_per_trade: Decimal
    mde_r_95: Decimal
    deflated_sharpe_prob: Decimal
    trials_counted: int
    prior_trials: str


def minimum_detectable_expectancy_r(
    n_trades: int,
    assumed_sigma_r: Decimal = Decimal("1.25"),
) -> Decimal:
    """Two-sided alpha=0.05, 80% power MDE in R units: 2.80 * sigma_R / sqrt(N)."""
    if n_trades <= 0:
        return Decimal("Infinity")
    mde = 2.80 * float(assumed_sigma_r) / math.sqrt(n_trades)
    return Decimal(f"{mde:.4f}")


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def deflated_sharpe_probability(
    sharpe_per_trade: float,
    n_trades: int,
    n_trials: int,
) -> float:
    """Approximate Deflated Sharpe Ratio probability (Bailey & Lopez de Prado).

    Note (Amendment A5 / E5): Because prior_trials is 'unknown', this is an UPPER BOUND.
    """
    if n_trades < 5 or n_trials < 1:
        return 0.0
    sr_std = math.sqrt((1.0 + 0.5 * sharpe_per_trade * sharpe_per_trade) / max(1, n_trades - 1))
    if sr_std <= 0:
        return 0.0
    if n_trials == 1:
        sr_zero = 0.0
    elif n_trials == 2:
        sr_zero = sr_std * 0.564
    else:
        z1 = math.sqrt(2.0 * math.log(n_trials))
        sr_zero = sr_std * (z1 - (math.log(math.log(n_trials)) + math.log(4.0 * math.pi)) / (2.0 * z1))
    return _norm_cdf((sharpe_per_trade - sr_zero) / sr_std)


def _block_bootstrap_by_iso_week(
    trades: Sequence[TradeRecord],
    bootstrap_draws: int,
    seed: int,
) -> tuple[Decimal, Decimal]:
    """Amendment E3: Block bootstrap resampled by ISO calendar week (B=2000, fixed seed)."""
    by_week: dict[tuple[int, int], list[float]] = defaultdict(list)
    for t in trades:
        dt = datetime.fromtimestamp(t.entry_epoch_sec, tz=timezone.utc)
        iso = dt.isocalendar()
        by_week[(iso.year, iso.week)].append(float(t.net_r))

    blocks = [by_week[k] for k in sorted(by_week.keys())]
    n_blocks = len(blocks)
    if n_blocks == 0:
        return ZERO, ZERO

    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(bootstrap_draws):
        total = 0.0
        cnt = 0
        for _ in range(n_blocks):
            blk = blocks[rng.randrange(n_blocks)]
            total += sum(blk)
            cnt += len(blk)
        means.append(total / cnt if cnt > 0 else 0.0)
    means.sort()
    return (
        Decimal(f"{means[int(0.025 * bootstrap_draws)]:.4f}"),
        Decimal(f"{means[int(0.975 * bootstrap_draws)]:.4f}"),
    )


def compute_metrics(
    trades: Sequence[TradeRecord],
    *,
    point_size: Decimal = Decimal("0.01"),
    estimated_risk_per_r_pct: Decimal = Decimal("0.5"),
    bootstrap_draws: int = 2000,
    seed: int = DEFAULT_SEED,
    trials_counted: int = 3,
) -> PerformanceMetrics:
    n = len(trades)
    if n == 0:
        return PerformanceMetrics(
            conditional_label="CONDITIONAL (simulated spread/slippage + ESTIMATE_UNVERIFIED commission)",
            estimated_risk_per_r_pct=estimated_risk_per_r_pct,
            trade_count=0,
            wins=0,
            losses=0,
            scratches=0,
            gap_interrupted_count=0,
            calendar_close_count=0,
            net_expectancy_r=ZERO,
            block_ci95_low_r=ZERO,
            block_ci95_high_r=ZERO,
            ci95_low_r=ZERO,
            ci95_high_r=ZERO,
            net_profit_factor=ZERO,
            max_drawdown_pct=ZERO,
            win_rate_pct=ZERO,
            avg_win_r=ZERO,
            avg_loss_r=ZERO,
            avg_win_to_loss=ZERO,
            median_stop_points=ZERO,
            total_cost_pct_of_gross_r=None,
            max_single_month_share_pct=None,
            sharpe_per_trade=ZERO,
            mde_r_95=Decimal("Infinity"),
            deflated_sharpe_prob=ZERO,
            trials_counted=trials_counted,
            prior_trials="unknown",
        )

    net_rs = [t.net_r for t in trades]
    scratches = sum(1 for t in trades if t.is_scratch)
    gap_int = sum(1 for t in trades if t.exit_reason == "GAP_INTERRUPTED")
    cal_close = sum(1 for t in trades if t.exit_reason == "CALENDAR_CLOSE")
    wins_list = [r for r in net_rs if r > ZERO]
    losses_list = [r for r in net_rs if r < ZERO]

    mean_r = sum(net_rs, ZERO) / Decimal(n)
    gross_win = sum(wins_list, ZERO)
    gross_loss = abs(sum(losses_list, ZERO))
    pf = (gross_win / gross_loss) if gross_loss > ZERO else (Decimal("999.99") if gross_win > ZERO else ZERO)

    avg_win = (gross_win / Decimal(len(wins_list))) if wins_list else ZERO
    avg_loss = (gross_loss / Decimal(len(losses_list))) if losses_list else ZERO
    w2l = (avg_win / avg_loss) if avg_loss > ZERO else ZERO
    win_rate = (Decimal(len(wins_list)) / Decimal(n)) * Decimal("100")

    # Median stop distance in MT5 points (E5)
    stop_pts = [float(t.initial_risk_price / point_size) for t in trades]
    med_stop_pts = Decimal(f"{median(stop_pts):.1f}")

    # Total cost as % of |sum(gross_r)| (E5)
    sum_gross = sum((t.gross_r for t in trades), ZERO)
    sum_cost = sum((t.cost_r for t in trades), ZERO)
    cost_pct_gross = (
        ((sum_cost / abs(sum_gross)) * Decimal("100")).quantize(Decimal("0.01"))
        if abs(sum_gross) > ZERO
        else None
    )

    # Max single calendar month share of total net R (E6 concentration check)
    total_net_r = sum(net_rs, ZERO)
    by_month: dict[tuple[int, int], Decimal] = defaultdict(lambda: ZERO)
    for t in trades:
        dt = datetime.fromtimestamp(t.entry_epoch_sec, tz=timezone.utc)
        by_month[(dt.year, dt.month)] += t.net_r
    if total_net_r > ZERO:
        max_m = max(by_month.values())
        max_month_share: Decimal | None = ((max_m / total_net_r) * Decimal("100")).quantize(Decimal("0.01"))
    else:
        max_month_share = None

    # Equity curve at fixed estimated_risk_per_r_pct per 1R
    equity = Decimal("100")
    peak = equity
    max_dd = ZERO
    for r in net_rs:
        equity += r * estimated_risk_per_r_pct
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd

    # Primary: calendar-week block bootstrap 95% CI (E3)
    blk_lo, blk_hi = _block_bootstrap_by_iso_week(trades, bootstrap_draws, seed)

    # Secondary: plain trade bootstrap 95% CI (E3)
    rng = random.Random(seed)
    float_rs = [float(r) for r in net_rs]
    means: list[float] = []
    for _ in range(bootstrap_draws):
        sample_sum = 0.0
        for _ in range(n):
            sample_sum += float_rs[rng.randrange(n)]
        means.append(sample_sum / n)
    means.sort()
    ci_lo = Decimal(f"{means[int(0.025 * bootstrap_draws)]:.4f}")
    ci_hi = Decimal(f"{means[int(0.975 * bootstrap_draws)]:.4f}")

    # Per-trade Sharpe & DSR
    f_mean = float(mean_r)
    if n > 1:
        var = sum((x - f_mean) ** 2 for x in float_rs) / (n - 1)
        std = math.sqrt(var)
        sharpe = (f_mean / std) if std > 0 else 0.0
    else:
        sharpe = 0.0

    dsr_p = deflated_sharpe_probability(sharpe, n, trials_counted)

    return PerformanceMetrics(
        conditional_label="CONDITIONAL (simulated spread/slippage + ESTIMATE_UNVERIFIED commission)",
        estimated_risk_per_r_pct=estimated_risk_per_r_pct,
        trade_count=n,
        wins=len(wins_list),
        losses=len(losses_list),
        scratches=scratches,
        gap_interrupted_count=gap_int,
        calendar_close_count=cal_close,
        net_expectancy_r=mean_r.quantize(Decimal("0.0001")),
        block_ci95_low_r=blk_lo,
        block_ci95_high_r=blk_hi,
        ci95_low_r=ci_lo,
        ci95_high_r=ci_hi,
        net_profit_factor=pf.quantize(Decimal("0.0001")),
        max_drawdown_pct=max_dd.quantize(Decimal("0.01")),
        win_rate_pct=win_rate.quantize(Decimal("0.01")),
        avg_win_r=avg_win.quantize(Decimal("0.0001")),
        avg_loss_r=avg_loss.quantize(Decimal("0.0001")),
        avg_win_to_loss=w2l.quantize(Decimal("0.0001")),
        median_stop_points=med_stop_pts,
        total_cost_pct_of_gross_r=cost_pct_gross,
        max_single_month_share_pct=max_month_share,
        sharpe_per_trade=Decimal(f"{sharpe:.4f}"),
        mde_r_95=minimum_detectable_expectancy_r(n),
        deflated_sharpe_prob=Decimal(f"{dsr_p:.4f}"),
        trials_counted=trials_counted,
        prior_trials="unknown",
    )
