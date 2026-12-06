# Stage S3 — XAUUSD Market Research & AI Strategy Blueprint

**Date (UTC):** 2026-12-06  
**Prepared by:** Project Team Leader (Quantitative Research & Engineering)  
**Predecessor:** Stage S2 Closed (`s2-phase5-closed`, `HAS_VALIDATED_DEFAULT_STRATEGY = False`, `37 / 41` trials remaining, Validation & OOS `2026-04-01 → 2026-11-28` 100% locked)  
**Prerequisite Completed:** `mt5-utc-fix-applied` (DST-aware true UTC timestamps in DB & bridge)

---

## 1. Executive Findings: What Actually Works vs. What Fails on XAUUSD

After surveying academic microstructure studies, institutional quant frameworks, and open-source Python/MT5 GitHub repositories (`dexorynlabs`, `BizShibe`, `quantumbotx`, `mt5-xauusd-bot`, etc.), XAUUSD bot strategies split cleanly into two groups:

### What Fails Live (Even When Backtests Look Green)
1. **Naive M1/M5 indicator scalpers (RSI/EMA cross):** Average gross move is too small relative to XAUUSD spread (`$0.20–$0.35/oz`) + news slippage (NFP/CPI/FOMC). Confirmed by our own Stage S2 Trials #1–#3 (`-0.08R` to `-0.13R`).
2. **Grid / Martingale / BUY-only bots:** Appear profitable during gold bull runs (+670% over 20 years) until a single macro liquidation (-10% to -20%) causes catastrophic drawdown or margin call.
3. **Unpurged ML / Deep Learning (LSTM/XGBoost predicting raw price):** Overfits historical regimes (In-Sample Sharpe `> 2.5`) and collapses Out-of-Sample (`< 0.0`).
4. **Slow multi-day trend systems on CFD swap accounts:** As seen in our Trial #4 (`H1-V2`), overnight swap financing (`2.0%–5.5%/yr` + Wednesday triple swap) cuts net expectancy in half and leaves the strategy vulnerable to bull-market drift.

### What Has Real Empirical Edge on XAUUSD
1. **Intraday Session Volatility Compression Breakout (Asian Range → London Open / NY Overlap):**
   - *Mechanism:* Asian session (`00:00–07:00 UTC`) consolidates in low volume; institutional order flow injects directional volatility at **London Open (`07:00–10:00 UTC`)** and **London/NY Overlap (`12:00–16:00 UTC`)**.
   - *Key Advantage:* Flat before daily rollover (`20:45 UTC`) = **zero overnight swap cost** and **zero weekend gap risk**.
2. **Liquidity Sweep / False-Breakout Mean Reversion (London Open & LBMA PM Fix):**
   - *Mechanism:* Stop-hunts pierce the Asian High/Low or spike ahead of the London Fix, then snap back inside the range once liquidity is absorbed. Symmetric long & short.
3. **AI Meta-Labeling (Walk-Forward Regime + Probability Filter):**
   - *How real quant/AI desks use ML:* Do **not** ask AI to predict tomorrow's gold price. Instead, pair a clean **rule-based entry** (Family #1 or #2) with a **Walk-Forward ML Meta-Model** (e.g., LightGBM / XGBoost / Logistic Regression trained on rolling past windows with purge gaps) that predicts `P(this setup is profitable after costs)` using stationary regime features (`ATR ratio`, `Asian range / D1 ATR`, `D1 trend slope`, `RSI`, `hour/day`, `volatility regime`). Only execute trades where `P(win) >= threshold`.

---

## 2. Stage S3 Ranked Strategy Candidates

All candidates operate on **clean true UTC bars**, use **ATR-adaptive stops**, and must beat **matched random entries** and **2× cost stress** before ever touching Validation (`2026-04-01 → 2026-08-01`) or OOS (`2026-08-01 → 2026-11-28`).

### Candidate S3-A (Primary — Start Here): **UTC Asian-Compression London/NY Breakout (H1)**
- **Timeframe:** H1 (with D1 ATR/trend context) on `2005-01-01 → 2025-06-19` (`20.47` years).
- **Zero Swap:** All open positions force-closed at `20:00 UTC` (flat overnight).
- **Entry Logic:**
  1. Compute Asian session box (`00:00–07:00 UTC`): `H_A`, `L_A`, `R_A = H_A - L_A`.
  2. **Compression Filter:** Only trade days where Asian range is compressed relative to daily volatility (`0.15 * ATR_D1 <= R_A <= 0.55 * ATR_D1`).
  3. **Execution Window:** `07:00–15:00 UTC` (London Open + NY Overlap).
  4. **Long:** H1 candle closes `> H_A` AND `Close > EMA(50)_H1` (or D1 trend aligned).
  5. **Short:** H1 candle closes `< L_A` AND `Close < EMA(50)_H1` (symmetric).
  6. Max 1 trade per direction per day.
- **Risk Management:**
  - Stop-Loss: `1.5 × ATR(14)_H1` (capped by opposite side of Asian range).
  - Exit: `2.0R` take-profit OR ATR trailing stop OR mandatory `20:00 UTC` EOD flat exit.
- **Why First:** Fixes *both* Stage S2 failure modes simultaneously — large enough H1 moves to beat spread, and zero overnight swap drag.

### Candidate S3-B (AI Layer on top of S3-A): **Walk-Forward AI Meta-Labeler (LightGBM / Logistic)**
- **Architecture:** Takes every candidate trigger from `S3-A` and evaluates stationary features (`R_A / ATR_D1`, `ATR_H1 / MA50(ATR_H1)`, `EMA20 - EMA50 normalized`, `RSI14`, `D1 return z-score`, `entry hour UTC`, `day of week`).
- **Validation Discipline:** Strict **Rolling Walk-Forward** (train on 3 years → purge 1 week → predict next 6 months out-of-sample, rolled across `2008–2025`). No global hyperparameter tuning.
- **Role:** Filters out low-probability choppy breakout days and improves Sharpe / Profit Factor without curve-fitting entries.

### Candidate S3-C (Secondary / Uncorrelated): **London Open Liquidity Sweep Reversal (H1/M15)**
- **Mechanism:** Price wicks beyond `H_A` or `L_A` during `07:00–10:00 UTC` and closes back inside the Asian range -> enter mean-reversion toward the midpoint / opposite boundary with stop just beyond the sweep wick (`1.2× ATR`).

---

## 3. Non-Negotiable Profit & Anti-Overfitting Gates (Protocol v2.0)

Before any S3 strategy is promoted to **Live Paper-Trading** in the Aurelia Dashboard, it must pass **all 6 gates**:
1. **Sample Size:** `>= 300` realized trades across Primary window.
2. **Net Expectancy:** Primary net expectancy `> +0.10R` per trade after realistic spread + commission (+ swap if held overnight), with **95% block-bootstrap CI strictly `> 0`**.
3. **Beats Random:** Strictly exceeds **95th percentile of 200 matched random-entry draws** (same holding time & long/short ratio).
4. **2× Cost Stress:** Remains net positive (`> 0R`) when spread & slippage are doubled.
5. **Symmetric / Regime Resilience:** Profitable in `>= 60%` of calendar years, and **both LONG and SHORT sides** must be non-destructive (no hiding behind a 20-year gold bull market).
6. **Locked Validation & OOS:** Tested **once** on `2026-04-01 → 2026-08-01` (Validation) and `2026-08-01 → 2026-11-28` (OOS) before enabling Paper-Trading in `Aurelia AI Copilot`.
