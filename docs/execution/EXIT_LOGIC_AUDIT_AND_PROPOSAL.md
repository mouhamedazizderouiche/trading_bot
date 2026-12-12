# Exit Logic Audit, Excursion Analysis & Architecture Proposal (Section B)

**Scope:** Read-only empirical audit of Session `#10` (`MetaQuotes-Demo`, `2026-12-11 02:42:51 → 03:08:45 UTC`, 11 completed trades, `22` broker deals) and current exit rules in `backend/app/domains/execution/services/auto_trading_engine.py`.  
**Status:** Proposal only — **existing exit rules have NOT been replaced pending independent review.**

---

## 1. Current Exit Logic Inventory (`auto_trading_engine.py`)

| Exit Mechanism | Scope | Current Rule | Status |
|---|---|---|---|
| **Hard Broker SL / TP** | All modes | Attached on `mt5.order_send` (`trend_3tf`: `SL = clamp(1.5×ATR_M5, $2.50, $5.00)`, `TP = 2.2 × SL`; `fast_scalp` [OFF]: `SL = clamp(ATR_M1, $1.50, $1.80)`, `TP = 2.0 × SL`) | Active |
| **Missing Broker SL Emergency Close** | All modes | If any open session position reports `sl <= 0` in MT5 snapshot, queues `close` intent & transitions session to `CLOSING` | Active |
| **Max Session Loss Kill-Switch** | All modes | `realized_net + floating_pnl <= -(budget_amount * max_session_loss_fraction)` → closes all positions & halts session | Active |
| **End-of-Duration Close** | All modes | `now >= scheduled_end_at` (`end_policy = close_all`) → closes all positions | Active |
| **Breakeven SL Trail (`modify_sl`)** | `trend_3tf` | Moves SL to `entry ± 0.05R` once unrealized move `>= 1.0R` | Active |
| **Reversal Cut / BE Trail** | `fast_scalp` | Disabled behind `ENABLE_EXPERIMENTAL_FAST_SCALP=false` | Disabled |

---

## 2. Actual Transaction-Cost Calculations (Session #10, `MetaQuotes-Demo`)

- **Empirical Live Spread (mean across all 11 trade windows in `market_quotes`):** **`$0.190/oz`** (`$19.00/lot` equivalent).
- **Entry Fill Slippage (`|fill_price - entry_price_ref|`):** observed range `$0.02` to `$0.22/oz` (e.g., Trade #1 `+$0.21` adverse, Trade #4 `-$0.15` adverse; Kill-switch close `#11842606873` `-$0.22/oz` adverse = `-$0.88` on `0.04` lot).
- **Commission / Swap / Fee on `MetaQuotes-Demo`:** `$0.00 / $0.00 / $0.00` (demo account).
- **Live Broker Equivalent Cost (conservative):** `$0.19` spread + `$0.07/oz` commission (`$7/lot` RT) + `$0.15` slippage = **`$0.41/oz` round-trip** (`~22–27%` of a `$1.50–$1.80` M1 stop, vs only `~4–8%` of a `$5–$10` H1/M5 structural stop).

---

## 3. Session #10 Measured Excursion, Hold-Time & Exit Efficiency (`n = 11` trades)

| Position ID | Side | Lots | Hold (s) | Open | Close | Realized (oz) | Net (USD) | MFE (oz) | MAE (oz) | Exit Eff (`Real/MFE`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `11842336509` | SELL | 0.07 | 371 | 3647.29 | 3649.71 | -2.42 | -16.94 | 1.04 | 2.25 | -232.7% |
| `11842386686` | SELL | 0.08 | 126 | 3649.42 | 3647.95 | +1.47 | +11.76 | 1.22 | 1.16 | 120.5% *(quote lag)* |
| `11842410190` | BUY | 0.07 | 44 | 3648.32 | 3647.11 | -1.21 | -8.47 | 0.00 | 2.29 | — |
| `11842420835` | SELL | 0.07 | 142 | 3647.12 | 3649.59 | -2.47 | -17.29 | 0.00 | 2.41 | — |
| `11842440874` | SELL | 0.07 | 30 | 3649.29 | 3647.65 | +1.64 | +11.48 | 1.60 | 0.38 | 102.5% *(quote lag)* |
| `11842446339` | BUY | 0.07 | 82 | 3647.69 | 3647.99 | +0.30 | +2.10 | 2.00 | 0.11 | **15.0%** |
| `11842469404` | BUY | 0.07 | 76 | 3650.01 | 3647.41 | -2.60 | -18.20 | 0.88 | 2.18 | -295.5% |
| `11842487976` | BUY | 0.07 | 20 | 3647.18 | 3644.89 | -2.29 | -16.03 | 0.22 | 1.81 | -1040.9% |
| `11842501000` | SELL | 0.06 | 38 | 3644.82 | 3643.52 | +1.30 | +7.80 | 2.17 | 0.60 | 59.9% |
| `11842579525` | SELL | 0.05 | 38 | 3644.57 | 3647.59 | -3.02 | -15.10 | 0.00 | 2.49 | — |
| `11842606873` | BUY | 0.04 | 5 | 3650.67 | 3649.41 | -1.26 | -5.04 | 0.00 | 1.19 | — |

### Summary Statistics
- **Winner / Loser Distribution:** `4` wins (`36.4%`), `7` losses (`63.6%`); Avg Winner = **`+$8.29`**, Avg Loser = **`-$13.87`**, Net Expectancy = **`-$5.81/trade`**, Total Net = **`-$63.93`**.
- **Average Favorable Excursion (MFE):** `0.83 oz` overall (`1.75 oz` on winners; `0.31 oz` on losers; `4/7` losers had `0.00 oz` MFE).
- **Average Adverse Excursion (MAE):** `1.53 oz` overall (`0.56 oz` on winners; `2.09 oz` on losers).
- **Holding-Time Distribution:** min `5s`, p25 `34s`, median `44s`, mean `88.4s`, p75 `104s`, max `371s`.
- **Aggregate Winner Exit Efficiency (`sum(real_oz) / sum(mfe_oz)`):** `4.71 / 6.99 = 67.4%`.

---

## 4. Proposed Exit Architecture for Independent Review (NOT Yet Implemented)

1. **Cost-Aware Initial Stop (`R_net`):** Express `1R` strictly in volatility units (`k_sl * ATR_M5` or structural swing) subject to `round_trip_cost / stop_dist <= 0.12` (refuse entries when spread+commission exceeds 12% of stop distance).
2. **No Sub-1R Profit-Locking:** Never tighten SL before `+1.0R` net of round-trip costs (eliminates the `15%` exit-efficiency stop-out seen on `#11842446339`).
3. **Volatility-Scaled Chandelier Trail After `+1.0R`:** At `+1.0R` net, move SL to net breakeven (`entry ± round_trip_cost`); above `+1.5R`, trail at `1.5 × ATR_M5` (never fixed dollars).
4. **Hard Time Stop Aligned to Setup Timeframe:** Close stagnant positions if neither `+1.0R` nor SL is reached within `N` completed M5 bars (e.g., 12 M5 bars = 60 min), avoiding overnight swap exposure on intraday setups.
