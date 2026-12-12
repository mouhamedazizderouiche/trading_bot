# Phase 1 — Database Schema & Migration Specification (Baseline v1.1)

See the approved architecture specification in `Trading_Bot_Architecture_Baseline_v1_1.pdf`.

## Summary
- **13 new tables:** `mt5_accounts`, `risk_profiles`, `trading_sessions` (rebuilt with partial unique index on 6 reserving states), `session_transitions`, `kill_flags`, `order_intents`, `intent_transitions`, `cost_estimates`, `broker_deals`, `position_cost_allocations`, `reconciliation_runs`, `discrepancies`, `worker_heartbeats`.
- **3 modified tables:** `positions` (monotonic stop CHECK + session/MT5/intent/protection/cost columns), `position_events` (widened event types + source/deal_ticket/intent_id), `strategy_signals` (general `indicators JSONB` + `proposed_stop_loss` + `reason`).
- **Retired ad-hoc tables:** `paper_trades`, `bot_execution_traces`.
- **Global invariants:** `Numeric(20, 8)` for monetary/price/volume/rate fields, `TIMESTAMPTZ` UTC timestamps, `JSONB` snapshots/redacted responses, PostgreSQL `BEFORE UPDATE OR DELETE` immutability triggers on all append-only tables (`session_transitions`, `intent_transitions`, `cost_estimates`, `broker_deals`, `position_cost_allocations`, `position_events`).
- **Alembic parent revision:** `a1b2c3d4e5f7`.
