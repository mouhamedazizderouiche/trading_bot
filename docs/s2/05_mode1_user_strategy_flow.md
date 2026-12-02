# Stage S2 — Mode 1 User-Defined Strategy Flow (v1.0)

**Scope:** Simulation and MT5 demo research only. Mode 1 allows a user to define their own strategy in a constrained, declarative JSON format, validate it, run it through the **exact same S2 validation harness**, and inspect an honest report.

---

## 1. End-to-End Flow

```mermaid
flowchart LR
  U["User Strategy JSON"] --> V["Schema & Bounds Validator (StrategyDefinition v1)"]
  V -->|Invalid| E["Plain-Language Validation Errors (Rejected)"]
  V -->|Valid + SHA-256| H["S2 Validation Harness (Same Engine, Costs & Controls)"]
  H --> R["Honest Report (Stamped: UNVALIDATED & CONDITIONAL)"]
  R -->|Passes All Gates + 4-8w Demo| P["Eligible for Demo Review (Explicit User Consent)"]
```

---

## 2. Security, Isolation & Resource Limits (Amendment A7)

1. **Zero arbitrary executable code:** Users submit JSON conforming strictly to [`01_strategy_definition_v1.schema.json`](file:///c:/xau-trading-platform/docs/s2/01_strategy_definition_v1.schema.json). No Python snippets, `eval()`, expressions, formulas, or custom scripts are ever accepted.
2. **Allowlisted building blocks only:** Only the allowlisted causal indicators, condition operators, mandatory stop-loss rules, and bounded parameter ranges defined in `StrategyDefinition v1` are permitted.
3. **Hard Resource & Structural Limits:**
   - Max JSON payload size: **`32 KB`**
   - Max JSON nesting depth: **`6`**
   - Max indicators: **`10`**; max conditions per side: **`8`**
   - Non-finite numbers (`NaN`, `Infinity`, `-Infinity`) and out-of-range values rejected immediately
   - Max backtest runtime per submission: **`30 seconds`**; max memory budget: **`256 MB`**
   - Verified via dedicated schema fuzz/abuse unit tests (oversized payload, deep nesting, extreme numbers, unknown fields).
4. **Platform OOS Isolation:** Mode 1 user submissions may run on **`Training` and `Validation` ONLY** — the data loader hard-blocks any Mode 1 run from accessing the platform `out_of_sample` partition.
5. **Per-User Trials Ledger:** Every user submission is logged in an isolated per-user ledger (`user_trials_<user_id>.jsonl`), never mixed into the platform library's 41-trial ledger.
6. **Plain-language validation errors:** Every schema or semantic violation returns a clear, human-readable error message pointing to the exact field path.
7. **Config identity:** Every validated user strategy receives a canonical SHA-256 hash (`config_sha256`) and records `schema_version = "1.1.0"` alongside every run.
8. **Signals only:** A Mode 1 strategy emits signals (`side`, mandatory `proposed_stop_loss`, `rationale`, `indicator_snapshot`) and can never bypass session limits, risk sizing, or kill controls.

---

## 3. Honest Reporting & `UNVALIDATED` Labelling

- Every Mode 1 backtest report is **prominently stamped `UNVALIDATED`** and **`CONDITIONAL`** until it passes every gate in [`04_validation_protocol_v1.md`](file:///c:/xau-trading-platform/docs/s2/04_validation_protocol_v1.md) (including `>= 300` trades, `PF >= 1.5`, `max DD <= 8%`, null controls, and 4–8 weeks MT5 demo forward test).
- Every report displays:
  - Explicit disclosure: *"Simulation/demo research only. A strategy may end in profit, loss, or no trades. No returns are promised."*
  - All exposure labelled **"estimated risk"**, never "maximum loss" or "safe".
  - Exact cost assumptions (`25`-point primary spread + `15`/`35` sensitivity + `22:00–01:00 UTC` doubled-spread rollover sensitivity + `ESTIMATE_UNVERIFIED` commission).
  - Trials count from the user's run ledger so repeated parameter tweaks are transparently visible.
- **OOS Protection:** Mode 1 exploratory runs operate on Training and Validation only by default; OOS evaluation requires an explicit one-shot freeze step and cannot be re-run iteratively to tune parameters.
