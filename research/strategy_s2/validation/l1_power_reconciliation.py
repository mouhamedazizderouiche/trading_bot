"""L1: Power Reconciliation (>= 300 seeds per level, ZERO real data, ZERO trials).

Declares ONE planning sigma_R = 1.63 and rho = 0.10 (matching K6 skewed trend-following payoff),
recomputes K5 analytic power (haircuts 100%/75%/50% + ESS), runs a 300-seed/level month-block
planted-edge power curve verifying realized sigma_R == ~1.63, and quantifies why empirical
skewed month-block power differs from the symmetric Normal approximation.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

import numpy as np

from research.strategy_s2.validation.k6_h4_calibration import (
    ANNUAL_EDGES_R,
    BOOTSTRAP_DRAWS,
    N_MONTHS,
    YEARS,
    _simulate_h4_trend_trades,
    _wilson_ci95,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "results" / "s2" / "l1_power_reconciliation"

PLANNING_SIGMA_R = 1.63
PLANNING_RHO = 0.10
ALPHA = 0.025
TARGET_ANNUAL_R = 5.0
SEEDS_PER_LEVEL = 300


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    lo, hi = -8.0, 8.0
    for _ in range(80):
        m = 0.5 * (lo + hi)
        if _norm_cdf(m) < p:
            lo = m
        else:
            hi = m
    return 0.5 * (lo + hi)


def compute_k5_analytic() -> dict:
    za = _norm_ppf(1.0 - ALPHA)
    z80 = _norm_ppf(0.80)
    rows = []
    for pct, n in ((100, 542), (75, 407), (50, 271)):
        rate = n / YEARS
        mu_tr = TARGET_ANNUAL_R / rate
        for rho in (0.00, PLANNING_RHO, 0.20):
            n_eff = n * (1.0 - rho) / (1.0 + rho)
            pwr = 100.0 * _norm_cdf(mu_tr * math.sqrt(n_eff) / PLANNING_SIGMA_R - za)
            mde_tr = (za + z80) * PLANNING_SIGMA_R / math.sqrt(n_eff)
            mde_yr = mde_tr * rate
            cls = (
                "RUN (>=80%)" if pwr >= 80.0 else
                "MARGINAL (70-80%)" if pwr >= 70.0 else
                "UNDERPOWERED (<70%)"
            )
            rows.append({
                "haircut_pct": pct,
                "n_trades": n,
                "trades_per_year": round(rate, 2),
                "mu_trade_r": round(mu_tr, 4),
                "rho": rho,
                "n_eff": round(n_eff, 1),
                "analytic_power_pct": round(pwr, 1),
                "mde80_per_trade_r": round(mde_tr, 4),
                "mde80_per_year_r": round(mde_yr, 2),
                "classification": cls,
            })
    return {
        "planning_sigma_r": PLANNING_SIGMA_R,
        "planning_rho": PLANNING_RHO,
        "alpha_one_sided": ALPHA,
        "target_annual_r": TARGET_ANNUAL_R,
        "rows": rows,
    }


def _month_block_bootstrap_ci95_low_fast(
    trades: list[tuple[int, float]],
    bootstrap_draws: int,
    seed: int,
) -> float:
    """Exact calendar-month block bootstrap (vectorized in NumPy, B=2000, N_MONTHS=245)."""
    sums = np.zeros(N_MONTHS, dtype=np.float64)
    cnts = np.zeros(N_MONTHS, dtype=np.int64)
    for m_idx, r in trades:
        sums[m_idx] += r
        cnts[m_idx] += 1
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, N_MONTHS, size=(bootstrap_draws, N_MONTHS))
    tot_s = sums[idx].sum(axis=1)
    tot_c = cnts[idx].sum(axis=1)
    means = np.where(tot_c > 0, tot_s / np.maximum(tot_c, 1), 0.0)
    means.sort()
    return float(means[int(0.025 * bootstrap_draws)])


def run_300_seed_power_curves() -> dict:
    za = _norm_ppf(1.0 - ALPHA)
    curves = {}
    for label, n_tr in (("N542_100pct", 542), ("N407_75pct", 407)):
        curve = {}
        rate = n_tr / YEARS
        for ann_r in ANNUAL_EDGES_R:
            dets = 0
            sigmas = []
            realized_ann = []
            for i in range(SEEDS_PER_LEVEL):
                seed = 20267000 + int(ann_r * 100) * 1000 + i + (0 if n_tr == 542 else 500000)
                trades, sig = _simulate_h4_trend_trades(n_tr, ann_r, seed, rho_month=PLANNING_RHO)
                lo = _month_block_bootstrap_ci95_low_fast(trades, BOOTSTRAP_DRAWS, seed)
                if lo > 0.0:
                    dets += 1
                sigmas.append(sig)
                realized_ann.append(sum(r for _, r in trades) / YEARS)

            emp_pwr = round(100.0 * dets / SEEDS_PER_LEVEL, 2)
            # Compare against symmetric Normal analytic power at the SAME realized sigma & N_eff(rho=0 vs actual intra-month variance)
            mean_sig = mean(sigmas)
            mu_tr = ann_r / rate
            analytic_rho0 = round(100.0 * _norm_cdf(mu_tr * math.sqrt(n_tr) / mean_sig - za), 2)
            n_eff_plan = n_tr * (1.0 - PLANNING_RHO) / (1.0 + PLANNING_RHO)
            analytic_rho_plan = round(100.0 * _norm_cdf(mu_tr * math.sqrt(n_eff_plan) / mean_sig - za), 2)

            curve[f"+{ann_r:.1f}R/yr"] = {
                "target_annual_r": ann_r,
                "target_per_trade_r": round(mu_tr, 4),
                "mean_realized_annual_r": round(mean(realized_ann), 3),
                "mean_simulated_sigma_r": round(mean_sig, 4),
                "detections": dets,
                "n_seeds": SEEDS_PER_LEVEL,
                "empirical_power_pct": emp_pwr,
                "empirical_wilson95_pct": _wilson_ci95(dets, SEEDS_PER_LEVEL),
                "analytic_normal_power_rho0_pct": analytic_rho0,
                "analytic_normal_power_rho010_pct": analytic_rho_plan,
            }
        curves[label] = curve
    return curves


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    k5 = compute_k5_analytic()
    curves = run_300_seed_power_curves()

    report = {
        "test": "L1_power_reconciliation_300_seeds",
        "real_data_used": False,
        "trials_consumed": 0,
        "planning_sigma_r": PLANNING_SIGMA_R,
        "planning_rho": PLANNING_RHO,
        "seeds_per_level": SEEDS_PER_LEVEL,
        "bootstrap_draws": BOOTSTRAP_DRAWS,
        "n_months": N_MONTHS,
        "k5_recomputed": k5,
        "power_curves_300_seeds": curves,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    out_json = OUT_DIR / "l1_power_reconciliation.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    h = hashlib.sha256(out_json.read_bytes()).hexdigest()
    (OUT_DIR / "SHA256SUMS.txt").write_text(f"{h}  l1_power_reconciliation.json\n", encoding="utf-8")

    print("=== L1 K5 Analytic Recomputed (planning sigma_R=1.63, rho=0.10) ===")
    for r in k5["rows"]:
        if r["rho"] in (0.0, PLANNING_RHO):
            print(
                f"  {r['haircut_pct']:3d}% (N={r['n_trades']:3d}, mu={r['mu_trade_r']:.4f}R) | rho={r['rho']:.2f} "
                f"N_eff={r['n_eff']:5.1f} | pwr={r['analytic_power_pct']:5.1f}% | MDE80={r['mde80_per_year_r']:4.2f}R/yr | {r['classification']}"
            )
    print("\n=== L1 300-Seed Empirical Power Curves vs Normal Analytic (sigma~1.63) ===")
    for lbl, c in curves.items():
        print(f"  -- {lbl} --")
        for ek, v in c.items():
            print(
                f"    {ek:>9s} | real_ann={v['mean_realized_annual_r']:+5.2f}R/y | sim_sigma={v['mean_simulated_sigma_r']:.3f} "
                f"| emp_pwr={v['detections']:3d}/300 ({v['empirical_power_pct']:5.2f}%, CI={v['empirical_wilson95_pct']}) "
                f"| norm_rho0={v['analytic_normal_power_rho0_pct']:5.2f}% | norm_rho0.10={v['analytic_normal_power_rho010_pct']:5.2f}%"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
