# Stage S2 — Market Regime, Rule-Based Selector & AI Advisor Specification (v1.1)

**Baseline compliance:** Enforces Architecture Baseline v1.1 Decision 9 (*"Future strategy recommendations never switch a strategy silently"*), Section 2 (*"Risk profiles change risk parameters only; they do not change strategy logic"*), and Amendments A6, A8, and A9.

---

## 1. Deterministic Market Regime Features (Causal & Fixed A Priori — Amendment A6)

All regime features are pure, DB-free functions computed **strictly from completed candles `≤ t`** within the current contiguous segment (rolling/expanding backward only; never future data; reset at every gap/segment boundary). All thresholds below are **fixed a priori** before any run.

| Feature | Definition | Output Type / Range |
| --- | --- | --- |
| `atr_points` | `ATR(14)` converted to MT5 points (`1 point = $0.01`) | `Decimal` |
| `atr_percentile_100` | Percentile rank of current `ATR(14)` over the last `100` completed M5 bars within the segment | `0..100` (`Decimal`) |
| `adx_14` | Wilder `ADX(14)` on completed M5 bars | `0..100` (`Decimal`) |
| `trend_efficiency_20` | Kaufman Efficiency Ratio: `|Close[t] - Close[t-20]| / sum(|Close[i] - Close[i-1]|)` | `0.0..1.0` (`Decimal`) |
| `ema_slope_points` | `EMA(20)[t] - EMA(20)[t-3]` in MT5 points (also H1 `EMA(50)` slope) | signed `Decimal` |
| `regime_state` | Deterministic classification from the features above | `TREND_UP`, `TREND_DOWN`, `RANGE`, `VOLATILE_EXPANSION`, `INSUFFICIENT_WARMUP` |
| `session_utc` | UTC time bucket of bar `t` | `ASIA` (01–07), `LONDON` (07–12), `OVERLAP` (12–16), `NY_LATE` (16–21), `ROLLOVER` (22–01), `TRANSITION` (21–22) |
| `spread_state` | Derived from configured/observed spread vs threshold | `NORMAL`, `ELEVATED`, `ROLLOVER_WIDE`, `UNAVAILABLE` |
| `scheduled_news_window` | Boolean flag from structured economic calendar (high-impact USD/macro event within `[-15m, +15m]`) | `true` / `false` (default `false` when no calendar is supplied, explicitly marked `calendar_source="none"`) |

### Deterministic Regime Classification Rules
1. If fewer than `100` completed bars exist in the current segment → `INSUFFICIENT_WARMUP` (no strategy eligible).
2. If `atr_percentile_100 >= 80` and `adx_14 >= 22` → `VOLATILE_EXPANSION`.
3. Else if `adx_14 >= 20` and `trend_efficiency_20 >= 0.30`:
   - `ema_slope_points > 0` → `TREND_UP`
   - `ema_slope_points < 0` → `TREND_DOWN`
4. Else if `adx_14 < 20` and `atr_percentile_100 < 75` → `RANGE`.
5. Otherwise → `NO_CLEAR_REGIME` (abstain / hold).

---

## 2. v1 Deterministic Rule-Based Selector (Backtested & Walk-Forward Evaluated)

The rule-based selector maps `(regime_state, session_utc, spread_state, scheduled_news_window)` to an eligible strategy from the frozen 4-strategy allowlist (or `NO_RECOMMENDATION`):

| Regime State | Session Gate | Safety Gate | Recommended Strategy |
| --- | --- | --- | --- |
| Any | `ROLLOVER` (`22:00–01:00 UTC`) | — | `NO_RECOMMENDATION` |
| Any | Any | `scheduled_news_window == true` or `spread_state == ELEVATED` | `NO_RECOMMENDATION` |
| `TREND_UP` or `TREND_DOWN` | `LONDON`, `OVERLAP` (`07:00–17:00`) | Clear | Primary: `s2_a_trend_pullback` (Secondary: `s2_b_pullback_window` if `atr_percentile_100 >= 55`) |
| `VOLATILE_EXPANSION` | `LONDON`, `OVERLAP` (`07:00–16:00`) | Clear | `s2_c_session_breakout` (or `s2_b_pullback_window`) |
| `RANGE` | `ASIA`, `NY_LATE` (`01:00–07:00`, `16:00–21:00`) | Clear | `s2_d_range_reversion` |
| `INSUFFICIENT_WARMUP` / `NO_CLEAR_REGIME` | Any | — | `NO_RECOMMENDATION` |

Every selection outputs a human-readable `rationale` listing the exact feature values that triggered the rule.

### Ship Gate for the Rule-Based Selector (Amendment A6)
The rule-based selector **ONLY ships** if, in walk-forward evaluation on Training/Validation (and confirmed once on OOS) at the `25`-point conditional spread tier, net of costs, it beats **BOTH**:
1. **Per-fold best single strategy** — chosen strictly inside **each fold's training window only** (never peeking at the fold's test window), AND
2. **Random strategy choice** (seeded uniform random selection among eligible library strategies).

If it fails to beat either baseline, the failure is documented honestly in the Phase 4 report and the platform defaults to a single strategy (or `NO EDGE` if none pass).

### Historical News-Blackout Status (Amendment A8)
- **Historical calendar source:** None currently bundled covering `2025-06-20 → 2026-11-28` UTC.
- **Timezone handling (when supplied):** All economic calendar events must carry explicit ISO-8601 UTC timestamps (`Z` / `+00:00`); naive timestamps are rejected.
- **Backtest status:** Until a verified historical economic calendar covering the full dataset period is frozen in a new protocol version, the `news_filter.blackout_high_impact` rule is marked **`UNTESTABLE`** in historical backtests (live-demo safety rule only; zero credit taken in backtest results).

---

## 3. AI Advisor Layer (OpenAI-Compatible LLM — Forward Demo Only)

### Critical Look-Ahead Prohibition
> [!CAUTION]
> **NO LLM IN HISTORICAL BACKTESTS.**
> Pre-trained LLMs have memorized historical macro news and gold price movements from 2025–2026. Using an LLM inside historical backtests would introduce severe, unmeasurable look-ahead bias. Therefore:
> - Historical backtests and walk-forward tests run **ONLY** the deterministic rule-based selector.
> - The LLM Advisor is **strictly forward-only on live MT5 demo sessions**, judged prospectively by logging every recommendation and measuring subsequent demo outcomes.

### Adapter Architecture
- **Single real adapter:** `OpenAICompatibleAdvisorAdapter` (pure HTTP `POST {base_url}/chat/completions`):
  - Configurable `base_url` (supports OpenAI-compatible APIs and local **Ollama** `http://127.0.0.1:11434/v1` with the same code).
  - Configurable `model` identifier.
  - `api_key` read **from environment variable only** (`ADVISOR_API_KEY`); never logged, never serialized, never committed.
  - Fixed `temperature = 0` for determinism, `tools = None` (no tool/function calling), explicit `timeout_seconds` (default `15s`), bounded retries (`max_retries = 2` with exponential backoff on network/5xx only; no retry on 4xx/schema failure).
- **Test adapter:** `MockAdvisorAdapter` for deterministic offline unit tests (valid responses, malformed JSON, out-of-allowlist strategy IDs, timeout/error fallback).

### Input Contract & Prompt-Injection Defense
The LLM receives **ONLY**:
1. The structured `RegimeSnapshot` JSON (computed deterministically from completed candles).
2. Structured upcoming/recent economic calendar events (`{time_utc, currency, impact, title}`).
3. Short headline summaries (max 160 chars each, max 5 headlines).

**News text is UNTRUSTED DATA.** Before prompt assembly, `sanitizer.py` enforces:
- Strip control characters, zero-width Unicode, markdown code fences, and HTML/XML tags.
- Strip/neutralize instruction-like phrases (`ignore previous instructions`, `system:`, `assistant:`, `override`, `execute order`, etc.).
- Truncate every headline to 160 chars and enclose all untrusted text inside explicit JSON data fields (`"untrusted_headlines": [...]`) with a system prompt instructing the model to treat them strictly as inert market context data.

### Strict Output JSON Schema (Validated & Rejected If Invalid)
The LLM MUST return a single JSON object matching:
```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["strategy_id", "rationale", "confidence", "evidence_refs", "risk_flags"],
  "properties": {
    "strategy_id": {
      "type": "string",
      "enum": [
        "s2_a_trend_pullback",
        "s2_b_pullback_window",
        "s2_c_session_breakout",
        "s2_d_range_reversion",
        "NO_RECOMMENDATION"
      ]
    },
    "rationale": { "type": "string", "minLength": 10, "maxLength": 400 },
    "confidence": { "type": "number", "minimum": 0.0, "maximum": 1.0 },
    "evidence_refs": {
      "type": "array",
      "minItems": 1,
      "maxItems": 6,
      "items": { "type": "string", "maxLength": 80 }
    },
    "risk_flags": {
      "type": "array",
      "maxItems": 6,
      "items": {
        "type": "string",
        "enum": [
          "HIGH_IMPACT_NEWS",
          "ELEVATED_SPREAD",
          "ROLLOVER_WINDOW",
          "LOW_LIQUIDITY",
          "MIXED_REGIME",
          "DATA_GAP_RECENT"
        ]
      }
    }
  }
}
```

### Hard Guardrails, PII/Secret Blocking & Fallback (Amendment A9)
- The LLM **cannot** place orders, modify risk profiles, edit strategy parameters, or invent new strategy IDs.
- **Zero sensitive data egress:** Account IDs, MT5 logins, server names, balances, equity, API keys, and JWT/bridge tokens are **strictly forbidden** from LLM payloads; `sanitizer.py` enforces a redaction/rejection guard before any outbound HTTP call.
- **Recommendation Expiry:** Every recommendation carries an explicit `expires_at_utc` (default `30 minutes` from `timestamp_utc`). Expired recommendations cannot be accepted and transition to `EXPIRED`.
- If the HTTP call times out, errors, returns non-JSON, fails schema validation, or outputs a `strategy_id` outside the allowlist → **reject output**, log the rejection, and **fall back** to the deterministic rule-based selector (or `NO_RECOMMENDATION` if degraded).

### Forward-Demo Evaluation Pre-Registration (Amendment A9)
- **Minimum duration:** `4–8 weeks` continuous forward evaluation on an MT5 demo account.
- **Primary metric:** Net expectancy in `R` (after actual recorded MT5 broker deal costs) and max drawdown %.
- **Comparison:** Sessions where the user **explicitly accepted** an LLM advisor recommendation (`advisor_accepted`) vs a parallel/control baseline running the fixed default strategy (`default_single`) over the same demo window.

---

## 4. Append-Only Recommendation Ledger

Every recommendation (whether from the rule-based selector or LLM advisor) is appended to `recommendations_ledger.jsonl` with:
- `recommendation_id` (UUID)
- `timestamp_utc`
- `expires_at_utc` (mandatory expiry; default `+30m`)
- `source` (`"rule_selector"` | `"llm_advisor"` | `"fallback_rule_selector"`)
- `model` and `model_version` (or `"deterministic_v1"`)
- `inputs_sha256` (canonical SHA-256 of `RegimeSnapshot` + sanitized calendar/headlines)
- `output` (validated JSON object)
- `user_decision` (`"PENDING"` → `"ACCEPTED"` | `"REJECTED"` | `"EXPIRED"`), `decision_actor`, `decision_timestamp_utc`

**Never auto-applied:** A recommendation cannot activate or switch a strategy until an explicit user decision (`ACCEPTED`) is recorded (Baseline v1.1 Decision 9).
