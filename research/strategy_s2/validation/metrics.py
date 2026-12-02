"""Metrics module: Decimal R-unit accounting, bootstrap CI, MDE, and DSR (Protocol v1.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math
import random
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
    net_expectancy_r: Decimal
    ci95_low_r: Decimal
    ci95_high_r: Decimal
    net_profit_factor: Decimal
    max_drawdown_pct: Decimal
    win_rate_pct: Decimal
    avg_win_r: Decimal
    avg_loss_r: Decimal
    avg_win_to_loss: Decimal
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

    Note (Amendment A5): Because prior_trials is 'unknown', this value is an UPPER BOUND.
    """
    if n_trades < 5 or n_trials < 1:
        return 0.0
    sr_std = math.sqrt((1.0 + 0.5 * sharpe_per_trade * sharpe_per_trade) / max(1, n_trades - 1))
    if sr_std <= 0:
        return 0.0
    # Expected max Sharpe across n_trials under null (Euler-Mascheroni approximation)
    if n_trials == 1:
        sr_zero = 0.0
    else:
        z1 = math.sqrt(2.0 * math.log(n_trials))
        sr_zero = sr_std * (z1 - (math.log(math.log(n_trials)) + math.log(4.0 * math.pi)) / (2.0 * z1)) if n_trials > 2 else sr_std * 0.564
    return _norm_cdf((sharpe_per_trade - sr_zero) / sr_std)


def compute_metrics(
    trades: Sequence[TradeRecord],
    *,
    estimated_risk_per_r_pct: Decimal = Decimal("0.5"),
    bootstrap_draws: int = 2000,
    seed: int = DEFAULT_SEED,
    trials_counted: int = 1,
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
            net_expectancy_r=ZERO,
            ci95_low_r=ZERO,
            ci95_high_r=ZERO,
            net_profit_factor=ZERO,
            max_drawdown_pct=ZERO,
            win_rate_pct=ZERO,
            avg_win_r=ZERO,
            avg_loss_r=ZERO,
            avg_win_to_loss=ZERO,
            sharpe_per_trade=ZERO,
            mde_r_95=Decimal("Infinity"),
            deflated_sharpe_prob=ZERO,
            trials_counted=trials_counted,
            prior_trials="unknown",
        )

    net_rs = [t.net_r for t in trades]
    scratches = sum(1 for t in trades if t.is_scratch)
    gap_int = sum(1 for t in trades if t.exit_reason == "GAP_INTERRUPTED")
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

    # Deterministic bootstrap 95% CI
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
        net_expectancy_r=mean_r.quantize(Decimal("0.0001")),
        ci95_low_r=ci_lo,
        ci95_high_r=ci_hi,
        net_profit_factor=pf.quantize(Decimal("0.0001")),
        max_drawdown_pct=max_dd.quantize(Decimal("0.01")),
        win_rate_pct=win_rate.quantize(Decimal("0.01")),
        avg_win_r=avg_win.quantize(Decimal("0.0001")),
        avg_loss_r=avg_loss.quantize(Decimal("0.0001")),
        avg_win_to_loss=w2l.quantize(Decimal("0.0001")),
        sharpe_per_trade=Decimal(f"{sharpe:.4f}"),
        mde_r_95=minimum_detectable_expectancy_r(n),
        deflated_sharpe_prob=Decimal(f"{dsr_p:.4f}"),
        trials_counted=trials_counted,
        prior_trials="unknown",
    )
