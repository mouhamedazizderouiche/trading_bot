import { useCallback, useEffect, useState } from "react";
import StrategyDisclosurePanel from "./StrategyDisclosurePanel";
import {
  emitMt5Notification,
  playMt5OrderOk,
  playMt5StopAlert,
  playUiClick,
  readSoundEnabled,
} from "./soundEffects";

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

type RiskProfileItem = {
  id: number;
  name: string;
  version: number;
  risk_per_trade_pct: number;
  max_session_loss_pct: number;
  max_trades_per_session: number;
  max_concurrent_positions: number;
};

type MT5Position = {
  ticket: number;
  symbol: string;
  side: string;
  volume: string;
  price_open: string;
  price_current: string;
  sl: string;
  tp: string;
  profit: string;
  swap: string;
  magic: number;
  time_utc: string;
};

type OrderIntentItem = {
  id: number;
  kind: string;
  status: string;
  mt5_order_ticket: number | null;
  mt5_position_id: number | null;
  mt5_retcode: number | null;
  snapshot: Record<string, unknown>;
  created_at: string;
};

type BrokerDealItem = {
  id: number;
  deal_ticket: number;
  entry_type: string;
  side: string;
  volume: number;
  price: number;
  profit: number;
  commission: number;
  swap: number;
  net: number;
  broker_timestamp: string;
};

type ActiveSessionData = {
  id: number;
  state: string;
  mode: string;
  strategy_mode?: string;
  instrument: string;
  magic_number: number;
  risk_profile: string;
  budget_amount: number;
  budget_currency: string;
  remaining_budget: number;
  realized_pnl: number;
  floating_pnl: number;
  net_pnl: number;
  net_pnl_pct: number;
  estimated_max_loss: number;
  scheduled_start_at: string;
  scheduled_end_at: string;
  seconds_remaining: number;
  end_policy: string;
  end_reason: string | null;
  live_evaluation?: {
    action: string;
    reason: string;
    regime?: string | null;
    selected_strategy?: string | null;
    confidence?: number | null;
  };
  open_positions: MT5Position[];
  recent_intents: OrderIntentItem[];
  recent_deals: BrokerDealItem[];
};

type DailyRiskState = {
  mt5_account_id: number;
  mt5_login: number;
  mt5_server: string;
  trading_day: string;
  reset_timezone: string;
  window_start_utc: string;
  next_reset_utc: string;
  currency: string;
  daily_loss_limit: number;
  realized_pnl: number;
  floating_pnl: number;
  total_net_pnl: number;
  remaining_allowance: number;
  is_locked: boolean;
  lock_reason: string | null;
  locked_at: string | null;
  reconciliation_ok: boolean;
  reconciliation_error: string | null;
};

type NewsBlackoutState = {
  enabled: boolean;
  is_blocked: boolean;
  before_minutes: number;
  after_minutes: number;
  active_event: {
    id: string;
    title: string;
    currency: string;
    impact: string;
    timestamp_utc: string;
    minutes_from_now: number;
  } | null;
  next_event: {
    id: string;
    title: string;
    currency: string;
    impact: string;
    timestamp_utc: string;
    minutes_from_now: number;
  } | null;
  reason: string | null;
};

type AutoTradingState = {
  server_time_utc: string;
  demo_only?: boolean;
  experimental_fast_scalp_enabled?: boolean;
  daily_risk?: DailyRiskState | null;
  news_blackout?: NewsBlackoutState | null;
  mt5_account: {
    bridge_online: boolean;
    login: number;
    server: string;
    trade_mode: string;
    margin_mode: string;
    currency: string;
    leverage: number;
    balance: number;
    equity: number;
    margin_free: number;
    floating_profit: number;
    open_positions: MT5Position[];
    reported_at: string;
  } | null;
  live_quote: {
    instrument: string;
    bid: number;
    ask: number;
    mid: number;
    spread: number;
    timestamp: string;
    fresh: boolean;
  } | null;
  risk_profiles: RiskProfileItem[];
  active_session: ActiveSessionData | null;
  recent_sessions: Array<{
    id: number;
    state: string;
    budget_amount: number;
    budget_currency: string;
    magic_number: number;
    scheduled_start_at: string;
    scheduled_end_at: string;
    end_reason: string | null;
  }>;
};

function fmtMoney(val: number | null | undefined, currency = "USD"): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  const sign = val < 0 ? "-" : "";
  return `${sign}${Math.abs(val).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

function fmtSignedMoney(val: number | null | undefined, currency = "USD"): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  const sign = val > 0 ? "+" : val < 0 ? "-" : "";
  return `${sign}${Math.abs(val).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

function fmtCountdown(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (hrs > 0) {
    return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(rem).padStart(2, "0")}s`;
  }
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

type AiDecisionLogEntry = {
  id: string;
  ts: string;
  price: number | null;
  action: string;
  regime: string | null;
  strategy: string | null;
  confidence: number | null;
  reason: string;
  kind: "evaluation" | "execution";
};

export default function AiBotLiveStudio({ authenticatedFetch }: Props) {
  const [state, setState] = useState<AutoTradingState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Simple Mode 2 customer inputs
  const [budgetAmount, setBudgetAmount] = useState(100);
  const [durationMinutes, setDurationMinutes] = useState(60);
  const [riskProfile, setRiskProfile] = useState("balanced");
  const [strategyMode, setStrategyMode] = useState<"adaptive_ai" | "fast_scalp" | "trend_3tf">("adaptive_ai");
  const [consentChecked, setConsentChecked] = useState(false);
  const [confirmEmergency, setConfirmEmergency] = useState(false);

  // Organized Active Session tabs & Live AI Decision Log
  const [sessionTab, setSessionTab] = useState<"positions" | "ai_log" | "orders">("positions");
  const [aiLogFilter, setAiLogFilter] = useState<"all" | "signals">("all");
  const [aiDecisionLog, setAiDecisionLog] = useState<AiDecisionLogEntry[]>([]);

  const loadState = useCallback(async () => {
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/live-state");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const json = (await resp.json()) as AutoTradingState;
      setState(json);
      if (json.active_session?.live_evaluation) {
        const ev = json.active_session.live_evaluation;
        const px = json.live_quote?.mid ?? null;
        const sigKey = `${json.active_session.id}|${ev.action}|${ev.regime ?? ""}|${ev.selected_strategy ?? ""}|${ev.reason}`;
        setAiDecisionLog((prev) => {
          if (prev.length > 0 && prev[0].id.startsWith(sigKey)) {
            return prev;
          }
          const entry: AiDecisionLogEntry = {
            id: `${sigKey}|${Date.now()}`,
            ts: new Date(json.server_time_utc || Date.now()).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            }),
            price: px,
            action: ev.action,
            regime: ev.regime ?? null,
            strategy: ev.selected_strategy && ev.selected_strategy !== "none" ? ev.selected_strategy : null,
            confidence: typeof ev.confidence === "number" ? ev.confidence : null,
            reason: ev.reason,
            kind: "evaluation",
          };
          return [entry, ...prev].slice(0, 50);
        });
      }
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Auto-Trade Bot state.");
    } finally {
      setLoading(false);
    }
  }, [authenticatedFetch]);

  useEffect(() => {
    void loadState();
    const id = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void loadState();
      }
    }, 2000);
    return () => window.clearInterval(id);
  }, [loadState]);

  async function handleStartSession() {
    if (!consentChecked) {
      setError("Please confirm the risk & autonomous trading consent checkbox first.");
      return;
    }
    if (budgetAmount < 100) {
      setError("Minimum session budget is 100.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          budget_amount: budgetAmount,
          duration_minutes: durationMinutes,
          risk_profile: riskProfile,
          strategy_mode: strategyMode,
          consent_acknowledged: consentChecked,
        }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Failed to start session (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as AutoTradingState;
      setState(json);
      setNotice(`Autonomous MT5 session #${json.active_session?.id ?? ""} started.`);
      playMt5OrderOk(readSoundEnabled());
      emitMt5Notification(
        "ok",
        `Auto-Trade Session #${json.active_session?.id ?? ""} Started`,
        `Budget ${budgetAmount} ${json.mt5_account?.currency ?? "USD"} · ${durationMinutes}m · ${riskProfile}.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start session.");
      playMt5StopAlert(readSoundEnabled());
    } finally {
      setBusy(false);
    }
  }

  async function handleStopSession(emergency: boolean) {
    if (!state?.active_session) return;
    setBusy(true);
    setError("");
    setNotice("");
    setConfirmEmergency(false);
    try {
      const url = emergency
        ? `/api/v1/sessions/${state.active_session.id}/emergency-stop`
        : `/api/v1/sessions/${state.active_session.id}/stop`;
      const resp = await authenticatedFetch(url, { method: "POST" });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Stop request failed (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as AutoTradingState;
      setState(json);
      const msg = emergency
        ? "Emergency Stop triggered: kill flag set & MT5 close orders queued."
        : "Stop Bot triggered: no new entries; closing open MT5 positions.";
      setNotice(msg);
      playMt5StopAlert(readSoundEnabled());
      emitMt5Notification("stop", emergency ? "Emergency Stop Triggered" : "Stop Bot Triggered", msg);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop session.");
    } finally {
      setBusy(false);
    }
  }

  const acct = state?.mt5_account ?? null;
  const quote = state?.live_quote ?? null;
  const active = state?.active_session ?? null;
  const currency = active?.budget_currency || acct?.currency || "USD";
  const selectedProfileObj = state?.risk_profiles.find((p) => p.name === riskProfile);

  return (
    <section className="ov-page-stack" aria-label="Autonomous Gold Trading Bot">
      {/* 1. REAL-TIME TOP TELEMETRY STRIP (PRICE + REAL MT5 BALANCE + BUDGET + WIN/LOSS) */}
      <div className="ov-panel" style={{ padding: "20px" }}>
        <header className="ov-panel-header" style={{ marginBottom: "16px" }}>
          <div className="ov-title-row">
            <h2 className="ov-panel-title">Auto-Trade Gold Bot (MT5 Mode 2)</h2>
            <span className={`ov-badge-muted ${acct?.bridge_online ? "ov-text-positive" : "ov-text-warning"}`}>
              {acct?.bridge_online
                ? `MT5 ${acct.trade_mode} · ${acct.margin_mode.toUpperCase()} · #${acct.login}`
                : "MT5 BRIDGE OFFLINE"}
            </span>
          </div>
          <span className="ov-mono-xs ov-text-secondary">
            {acct ? `${acct.server} · Leverage 1:${acct.leverage}` : "Connect MetaTrader 5"}
          </span>
        </header>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "12px",
          }}
        >
          {/* Live Gold Price */}
          <div className="aq-kpi-card">
            <div className="aq-kpi-top">
              <span className="ov-label-sm">REAL-TIME GOLD (XAUUSD)</span>
              <span className={`ov-mono-xs ${quote?.fresh ? "ov-text-positive" : "ov-text-warning"}`}>
                {quote?.fresh ? "LIVE" : "STALE"}
              </span>
            </div>
            <div className="aq-kpi-val-row">
              <span className="aq-kpi-value">
                {quote ? `$${quote.mid.toFixed(2)}` : "—"}
              </span>
              <span className="aq-kpi-delta ov-text-gold">
                {quote ? `±${quote.spread.toFixed(2)}` : ""}
              </span>
            </div>
            <div className="ov-mono-xs ov-text-secondary" style={{ marginTop: "4px" }}>
              {quote ? `Bid ${quote.bid.toFixed(2)} / Ask ${quote.ask.toFixed(2)}` : "Waiting for MT5 tick"}
            </div>
          </div>

          {/* Real MT5 Account Balance & Equity */}
          <div className="aq-kpi-card">
            <div className="aq-kpi-top">
              <span className="ov-label-sm">REAL MT5 BALANCE</span>
              <span className="ov-mono-xs ov-text-secondary">{acct?.trade_mode ?? "—"}</span>
            </div>
            <div className="aq-kpi-val-row">
              <span className="aq-kpi-value">
                {acct ? fmtMoney(acct.balance, acct.currency) : "Unavailable"}
              </span>
            </div>
            <div className="ov-mono-xs ov-text-secondary" style={{ marginTop: "4px" }}>
              {acct ? `Live Equity: ${fmtMoney(acct.equity, acct.currency)}` : "Start MT5 bridge"}
            </div>
          </div>

          {/* Session Budget & Remaining Budget */}
          <div className="aq-kpi-card">
            <div className="aq-kpi-top">
              <span className="ov-label-sm">SESSION BUDGET</span>
              <span className="ov-mono-xs ov-text-gold">
                {active ? active.state : "READY"}
              </span>
            </div>
            <div className="aq-kpi-val-row">
              <span className="aq-kpi-value">
                {active
                  ? fmtMoney(active.remaining_budget, currency)
                  : fmtMoney(budgetAmount, currency)}
              </span>
            </div>
            <div className="ov-mono-xs ov-text-secondary" style={{ marginTop: "4px" }}>
              {active
                ? `Allocated: ${fmtMoney(active.budget_amount, currency)} · Est. Max Loss: ${fmtMoney(active.estimated_max_loss, currency)}`
                : "Minimum 100 · Auto-closes at end of duration"}
            </div>
          </div>

          {/* Real-Time Win / Loss P&L */}
          <div className="aq-kpi-card">
            <div className="aq-kpi-top">
              <span className="ov-label-sm">REAL-TIME WIN / LOSS</span>
              <span className="ov-mono-xs ov-text-secondary">
                {active ? `${active.net_pnl_pct >= 0 ? "+" : ""}${active.net_pnl_pct.toFixed(2)}%` : "IDLE"}
              </span>
            </div>
            <div className="aq-kpi-val-row">
              <span
                className={`aq-kpi-value ${
                  active
                    ? active.net_pnl > 0
                      ? "ov-text-positive"
                      : active.net_pnl < 0
                        ? "ov-text-negative"
                        : ""
                    : ""
                }`}
              >
                {active ? fmtSignedMoney(active.net_pnl, currency) : `0.00 ${currency}`}
              </span>
            </div>
            <div className="ov-mono-xs ov-text-secondary" style={{ marginTop: "4px" }}>
              {active
                ? `Floating: ${fmtSignedMoney(active.floating_pnl, currency)} · Realized: ${fmtSignedMoney(active.realized_pnl, currency)}`
                : "Calculated strictly from MT5 broker positions & deals"}
            </div>
          </div>
        </div>
      </div>

      {error && (
        <div className="ov-panel" role="alert" style={{ padding: "12px 16px", borderLeft: "3px solid #e06c75" }}>
          <span className="ov-text-negative">{error}</span>
        </div>
      )}
      {notice && (
        <div className="ov-panel" role="status" style={{ padding: "12px 16px", borderLeft: "3px solid #3fb984" }}>
          <span className="ov-text-positive">{notice}</span>
        </div>
      )}

      {/* 2. P0 ACCOUNT-LEVEL DAILY RISK CAP PANEL */}
      {state?.daily_risk && (
        <article
          className="ov-panel"
          style={{
            padding: "16px 20px",
            borderLeft: state.daily_risk.is_locked ? "3px solid #e06c75" : "3px solid #3fb984",
          }}
          aria-label="Account Daily Risk Cap"
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px", marginBottom: "10px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <strong className="ov-panel-title">Account Daily Loss Cap</strong>
              <span className={`ov-badge ${state.daily_risk.is_locked ? "ov-badge-red" : "ov-badge-green"}`}>
                {state.daily_risk.is_locked ? "DAILY LOCK ENGAGED" : "ACTIVE"}
              </span>
              <span className="ov-mono-xs ov-text-secondary">
                MT5 #{state.daily_risk.mt5_login} · {state.daily_risk.mt5_server} · Day {state.daily_risk.trading_day} ({state.daily_risk.reset_timezone})
              </span>
            </div>
            <span className="ov-mono-xs ov-text-secondary">
              Next Reset: {state.daily_risk.next_reset_utc.slice(0, 19).replace("T", " ")} UTC
            </span>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: "12px" }}>
            <div>
              <div className="ov-label-sm">DAILY REALIZED P&amp;L</div>
              <div className={`ov-mono-md ${state.daily_risk.realized_pnl >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
                {fmtSignedMoney(state.daily_risk.realized_pnl, state.daily_risk.currency)}
              </div>
            </div>
            <div>
              <div className="ov-label-sm">LIVE FLOATING P&amp;L</div>
              <div className={`ov-mono-md ${state.daily_risk.floating_pnl >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
                {fmtSignedMoney(state.daily_risk.floating_pnl, state.daily_risk.currency)}
              </div>
            </div>
            <div>
              <div className="ov-label-sm">REMAINING DAILY ALLOWANCE</div>
              <div className={`ov-mono-md ${state.daily_risk.is_locked ? "ov-text-negative" : "ov-text-positive"}`}>
                {fmtMoney(state.daily_risk.remaining_allowance, state.daily_risk.currency)} / {fmtMoney(state.daily_risk.daily_loss_limit, state.daily_risk.currency)}
              </div>
            </div>
            <div>
              <div className="ov-label-sm">RECONCILIATION</div>
              <div className={`ov-mono-xs ${state.daily_risk.reconciliation_ok ? "ov-text-positive" : "ov-text-negative"}`}>
                {state.daily_risk.reconciliation_ok ? "Broker deals & snapshot verified" : (state.daily_risk.reconciliation_error || "Reconciliation failed (fail closed)")}
              </div>
            </div>
          </div>

          {state.daily_risk.is_locked && state.daily_risk.lock_reason && (
            <p className="ov-mono-xs ov-text-negative" style={{ marginTop: "10px", marginBottom: 0 }}>
              {state.daily_risk.lock_reason}
            </p>
          )}
        </article>
      )}

      {/* 2b. P1 USD HIGH-IMPACT NEWS BLACKOUT GUARD */}
      {state?.news_blackout && (
        <article
          className="ov-panel"
          style={{
            padding: "12px 20px",
            borderLeft: state.news_blackout.is_blocked ? "3px solid #e06c75" : "3px solid #61afef",
          }}
          aria-label="USD High-Impact News Blackout Guard"
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <strong className="ov-body-md">USD Macro News Guard</strong>
              <span className={`ov-badge ${state.news_blackout.is_blocked ? "ov-badge-red" : "ov-badge-green"}`}>
                {state.news_blackout.is_blocked ? "NEWS BLACKOUT ACTIVE" : "CLEAR"}
              </span>
              <span className="ov-mono-xs ov-text-secondary">
                Window: -{state.news_blackout.before_minutes}m / +{state.news_blackout.after_minutes}m
              </span>
            </div>
            {state.news_blackout.next_event && (
              <span className="ov-mono-xs ov-text-secondary">
                Next HIGH USD Event: <strong>{state.news_blackout.next_event.title}</strong> ·{" "}
                {state.news_blackout.next_event.timestamp_utc.slice(0, 16).replace("T", " ")} UTC
              </span>
            )}
          </div>
          {state.news_blackout.is_blocked && state.news_blackout.reason && (
            <p className="ov-mono-xs ov-text-negative" style={{ marginTop: "6px", marginBottom: 0 }}>
              {state.news_blackout.reason}
            </p>
          )}
        </article>
      )}

      {/* 3. HONEST STRATEGY DISCLOSURE PANEL (ALL UNVALIDATED · ZERO PROFIT CLAIMS) */}
      <StrategyDisclosurePanel />

      {/* 3. SIMPLE CUSTOMER SETUP OR LIVE SESSION CONTROLS */}
      {!active ? (
        <article className="ov-panel" style={{ padding: "20px" }}>
          <header className="ov-panel-header" style={{ marginBottom: "16px" }}>
            <div>
              <h3 className="ov-panel-title">Start Autonomous Trading Session</h3>
              <p className="ov-body-md ov-text-secondary" style={{ marginTop: "4px" }}>
                Choose your budget (minimum 100), duration, and risk profile. The bot handles all BUY/SELL orders, stop-loss protection, and automatic closure when time ends.
              </p>
            </div>
          </header>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "16px",
              marginBottom: "16px",
            }}
          >
            {/* Budget >= 100 */}
            <div>
              <label className="ov-label-sm" htmlFor="auto-budget-input">
                TRADING BUDGET (MIN 100 {currency})
              </label>
              <input
                id="auto-budget-input"
                type="number"
                min={100}
                step={10}
                value={budgetAmount}
                onChange={(e) => setBudgetAmount(Math.max(100, Number(e.target.value) || 100))}
                className="aq-chat-input"
                style={{ width: "100%", marginTop: "6px" }}
              />
              <div style={{ display: "flex", gap: "6px", marginTop: "8px", flexWrap: "wrap" }}>
                {[100, 250, 500, 1000].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    className={`ov-tf-btn ${budgetAmount === preset ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setBudgetAmount(preset);
                    }}
                  >
                    {preset}
                  </button>
                ))}
              </div>
            </div>

            {/* Duration */}
            <div>
              <label className="ov-label-sm" htmlFor="auto-duration-input">
                DURATION (MINUTES)
              </label>
              <input
                id="auto-duration-input"
                type="number"
                min={5}
                max={1440}
                step={5}
                value={durationMinutes}
                onChange={(e) => setDurationMinutes(Math.max(5, Math.min(1440, Number(e.target.value) || 60)))}
                className="aq-chat-input"
                style={{ width: "100%", marginTop: "6px" }}
              />
              <div style={{ display: "flex", gap: "6px", marginTop: "8px", flexWrap: "wrap" }}>
                {[
                  { label: "15m", val: 15 },
                  { label: "30m", val: 30 },
                  { label: "1h", val: 60 },
                  { label: "4h", val: 240 },
                ].map((opt) => (
                  <button
                    key={opt.val}
                    type="button"
                    className={`ov-tf-btn ${durationMinutes === opt.val ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setDurationMinutes(opt.val);
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Risk Profile */}
            <div>
              <span className="ov-label-sm">RISK PROFILE</span>
              <div style={{ display: "flex", gap: "6px", marginTop: "6px", flexWrap: "wrap" }}>
                {(state?.risk_profiles ?? []).map((prof) => (
                  <button
                    key={prof.name}
                    type="button"
                    className={`ov-tf-btn ${riskProfile === prof.name ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setRiskProfile(prof.name);
                    }}
                    style={{ textTransform: "capitalize" }}
                  >
                    {prof.name}
                  </button>
                ))}
              </div>
              {selectedProfileObj && (
                <p className="ov-mono-xs ov-text-secondary" style={{ marginTop: "8px" }}>
                  Estimated risk / trade: {selectedProfileObj.risk_per_trade_pct}% · Estimated max session loss:{" "}
                  {selectedProfileObj.max_session_loss_pct}% ({fmtMoney((budgetAmount * selectedProfileObj.max_session_loss_pct) / 100, currency)})
                </p>
              )}
            </div>
            {/* Strategy Mode */}
            <div>
              <span className="ov-label-sm">EXECUTION STRATEGY</span>
              <div style={{ display: "flex", gap: "6px", marginTop: "6px", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className={`ov-tf-btn ${strategyMode === "adaptive_ai" ? "active" : ""}`}
                  onClick={() => {
                    playUiClick(readSoundEnabled());
                    setStrategyMode("adaptive_ai");
                  }}
                >
                  Adaptive AI Multi-Strategy (Auto-Switch · Demo)
                </button>
                <button
                  type="button"
                  className={`ov-tf-btn ${strategyMode === "trend_3tf" ? "active" : ""}`}
                  onClick={() => {
                    playUiClick(readSoundEnabled());
                    setStrategyMode("trend_3tf");
                  }}
                >
                  Intraday Baseline (3-TF Strict · Demo)
                </button>
                {state?.experimental_fast_scalp_enabled && (
                  <button
                    type="button"
                    className={`ov-tf-btn ${strategyMode === "fast_scalp" ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setStrategyMode("fast_scalp");
                    }}
                  >
                    Experimental Fast Scalp (UNVALIDATED)
                  </button>
                )}
              </div>
              <p className="ov-mono-xs ov-text-secondary" style={{ marginTop: "8px" }}>
                {strategyMode === "adaptive_ai"
                  ? "Adaptive AI classifies the live market regime and switches across 6 strategies: S3-E H4 Donchian, S4-A H1 Breakout, trend_3tf, pullback_value (Plan A), breakout_retest (Plan B), and mean_reversion_sr (Plan C) — with 3-stage profit-lock trailing stop and full risk guards."
                  : "Demo-only execution harness (no profit claims). Active guard: London/NY 07:00–20:00 UTC, spread guard, max session loss kill-switch, and broker-side SL/TP."}
              </p>
            </div>
          </div>

          {/* Explicit Client Consent (Baseline Section 10) */}
          <label
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: "10px",
              padding: "12px",
              background: "rgba(255,255,255,0.03)",
              borderRadius: "6px",
              marginBottom: "16px",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={consentChecked}
              onChange={(e) => setConsentChecked(e.target.checked)}
              style={{ marginTop: "3px" }}
            />
            <span className="ov-body-md ov-text-secondary">
              I consent to autonomous MT5 trading for this session. I understand that a session can end in profit, loss, or with no trades, that calculated risk is an <strong>estimated risk</strong> (not a guaranteed maximum loss due to gaps/slippage), and that all positions will be requested to close automatically at session end.
            </span>
          </label>

          <button
            type="button"
            className="aq-btn-full"
            disabled={busy || loading || !acct?.bridge_online || !consentChecked || Boolean(state?.daily_risk?.is_locked)}
            onClick={() => void handleStartSession()}
          >
            {busy
              ? "Starting Autonomous Session..."
              : state?.daily_risk?.is_locked
                ? "Daily Account Loss Lock Engaged (Trading Blocked)"
                : !acct?.bridge_online
                  ? "Connect MetaTrader 5 Bridge to Start"
                  : `Start Autonomous Bot (${budgetAmount} ${currency} · ${durationMinutes} min)`}
          </button>
        </article>
      ) : (
        <article className="ov-panel" style={{ padding: "20px" }}>
          <header className="ov-panel-header" style={{ marginBottom: "14px" }}>
            <div className="ov-title-row">
              <h3 className="ov-panel-title">
                Active Session #{active.id} · {active.state}
              </h3>
              <span className="ov-pair-chip">Time Left: {fmtCountdown(active.seconds_remaining)}</span>
              <span className="ov-badge-muted">Magic #{active.magic_number}</span>
            </div>
            <span className="ov-mono-xs ov-text-secondary">
              End Policy: Auto Close All · Risk Profile: {active.risk_profile}
            </span>
          </header>

          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginBottom: "16px" }}>
            <button
              type="button"
              className="aq-btn-neutral"
              disabled={busy || active.state === "CLOSING"}
              onClick={() => void handleStopSession(false)}
            >
              Stop Bot (Close All)
            </button>
            <button
              type="button"
              className="aq-btn-danger-outline"
              disabled={busy}
              onClick={() => setConfirmEmergency(true)}
            >
              Emergency Stop
            </button>
          </div>

          {confirmEmergency && (
            <div
              role="dialog"
              aria-label="Confirm Emergency Stop"
              style={{
                padding: "14px",
                marginBottom: "16px",
                border: "1px solid #e06c75",
                borderRadius: "6px",
                background: "rgba(224, 108, 117, 0.08)",
              }}
            >
              <p className="ov-body-md ov-text-primary" style={{ marginBottom: "10px" }}>
                <strong>Confirm Emergency Stop?</strong> This immediately locks the session kill flag, blocks all new entries, and submits market close orders to MT5 for all open positions in Session #{active.id}.
              </p>
              <div style={{ display: "flex", gap: "8px" }}>
                <button
                  type="button"
                  className="aq-btn-danger-outline"
                  disabled={busy}
                  onClick={() => void handleStopSession(true)}
                >
                  Yes, Execute Emergency Stop
                </button>
                <button
                  type="button"
                  className="aq-btn-neutral"
                  onClick={() => setConfirmEmergency(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {active.live_evaluation && (
            <div
              style={{
                padding: "10px 14px",
                marginBottom: "14px",
                borderRadius: "6px",
                background: "rgba(255,255,255,0.03)",
                borderLeft: "3px solid #d6b15e",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <span className="ov-mono-xs ov-text-gold">
                  LIVE SIGNAL: {active.live_evaluation.action}
                </span>
                {active.live_evaluation.regime && (
                  <span
                    className="ov-mono-xs"
                    style={{
                      padding: "2px 7px",
                      borderRadius: "4px",
                      background: "rgba(214, 177, 94, 0.14)",
                      color: "#e6c97a",
                    }}
                  >
                    REGIME: {active.live_evaluation.regime}
                  </span>
                )}
                {active.live_evaluation.selected_strategy && active.live_evaluation.selected_strategy !== "none" && (
                  <span
                    className="ov-mono-xs"
                    style={{
                      padding: "2px 7px",
                      borderRadius: "4px",
                      background: "rgba(94, 177, 214, 0.14)",
                      color: "#8ed0f0",
                    }}
                  >
                    STRATEGY: {active.live_evaluation.selected_strategy}
                  </span>
                )}
                {typeof active.live_evaluation.confidence === "number" && (
                  <span
                    className="ov-mono-xs"
                    style={{
                      padding: "2px 7px",
                      borderRadius: "4px",
                      background: "rgba(74, 222, 128, 0.14)",
                      color: "#86efac",
                    }}
                  >
                    AI SCORE: {active.live_evaluation.confidence}%
                  </span>
                )}
              </div>
              <p className="ov-body-md ov-text-secondary" style={{ marginTop: "3px" }}>
                {active.live_evaluation.reason}
              </p>
            </div>
          )}

          {/* Organized Session Workspace Tabs */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "10px",
              flexWrap: "wrap",
              marginBottom: "14px",
              paddingBottom: "10px",
              borderBottom: "1px solid rgba(255,255,255,0.08)",
            }}
          >
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
              <button
                type="button"
                className={`ov-tf-btn ${sessionTab === "positions" ? "active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("positions");
                }}
              >
                Open Positions ({active.open_positions.length})
              </button>
              <button
                type="button"
                className={`ov-tf-btn ${sessionTab === "ai_log" ? "active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("ai_log");
                }}
              >
                Live AI Decision Log ({aiDecisionLog.length})
              </button>
              <button
                type="button"
                className={`ov-tf-btn ${sessionTab === "orders" ? "active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("orders");
                }}
              >
                Orders &amp; Deals ({active.recent_intents.length + active.recent_deals.length})
              </button>
            </div>
            <span className="ov-mono-xs ov-text-secondary">
              Engine: <strong className="ov-text-gold">{active.strategy_mode ?? "adaptive_ai"}</strong>
            </span>
          </div>

          {sessionTab === "positions" && (
            <>
              <h4 className="ov-label-sm" style={{ marginBottom: "8px" }}>
                LIVE OPEN MT5 POSITIONS ({active.open_positions.length})
              </h4>
              {active.open_positions.length === 0 ? (
                <p className="ov-empty-msg">
                  No open MT5 positions right now. Bot is monitoring live MT5 candles automatically.
                </p>
              ) : (
                <div style={{ overflowX: "auto", marginBottom: "8px" }}>
                  <table className="mdt-table" style={{ width: "100%" }}>
                    <thead>
                      <tr>
                        <th>Ticket</th>
                        <th>Side</th>
                        <th>Lots</th>
                        <th>Entry</th>
                        <th>Current</th>
                        <th>Broker SL</th>
                        <th>Broker TP</th>
                        <th>Live P&amp;L</th>
                      </tr>
                    </thead>
                    <tbody>
                      {active.open_positions.map((pos) => {
                        const pnl = Number(pos.profit) + Number(pos.swap);
                        return (
                          <tr key={pos.ticket}>
                            <td>#{pos.ticket}</td>
                            <td className={pos.side === "BUY" ? "ov-text-positive" : "ov-text-negative"}>
                              {pos.side}
                            </td>
                            <td>{pos.volume}</td>
                            <td>{Number(pos.price_open).toFixed(2)}</td>
                            <td>{Number(pos.price_current).toFixed(2)}</td>
                            <td>{Number(pos.sl) > 0 ? Number(pos.sl).toFixed(2) : "UNVERIFIED"}</td>
                            <td>{Number(pos.tp) > 0 ? Number(pos.tp).toFixed(2) : "—"}</td>
                            <td className={pnl >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                              {fmtSignedMoney(pnl, currency)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {sessionTab === "ai_log" && (
            <div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "8px",
                  flexWrap: "wrap",
                  marginBottom: "10px",
                }}
              >
                <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                  <button
                    type="button"
                    className={`ov-tf-btn ${aiLogFilter === "all" ? "active" : ""}`}
                    onClick={() => setAiLogFilter("all")}
                  >
                    All Decisions ({aiDecisionLog.length})
                  </button>
                  <button
                    type="button"
                    className={`ov-tf-btn ${aiLogFilter === "signals" ? "active" : ""}`}
                    onClick={() => setAiLogFilter("signals")}
                  >
                    Trade Signals Only
                  </button>
                </div>
                {aiDecisionLog.length > 0 && (
                  <button
                    type="button"
                    className="aq-btn-neutral"
                    style={{ padding: "4px 10px", fontSize: "11px" }}
                    onClick={() => setAiDecisionLog([])}
                  >
                    Clear Log
                  </button>
                )}
              </div>

              {(() => {
                const filtered =
                  aiLogFilter === "signals"
                    ? aiDecisionLog.filter((e) => e.action === "BUY" || e.action === "SELL")
                    : aiDecisionLog;
                if (filtered.length === 0) {
                  return (
                    <p className="ov-empty-msg">
                      {aiLogFilter === "signals"
                        ? "No BUY/SELL trade signals captured yet while watching this tab."
                        : "Waiting for live AI evaluation ticks..."}
                    </p>
                  );
                }
                return (
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: "8px",
                      maxHeight: "340px",
                      overflowY: "auto",
                      paddingRight: "4px",
                    }}
                  >
                    {filtered.map((entry) => {
                      const actionColor =
                        entry.action === "BUY"
                          ? "#4ade80"
                          : entry.action === "SELL"
                            ? "#f87171"
                            : entry.action === "HOLD"
                              ? "#e6c97a"
                              : "#94a3b8";
                      return (
                        <div
                          key={entry.id}
                          style={{
                            padding: "10px 12px",
                            borderRadius: "6px",
                            background: "rgba(255,255,255,0.025)",
                            border: "1px solid rgba(255,255,255,0.06)",
                            borderLeft: `3px solid ${actionColor}`,
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "8px",
                              flexWrap: "wrap",
                              marginBottom: "4px",
                            }}
                          >
                            <span className="ov-mono-xs ov-text-secondary">{entry.ts}</span>
                            {entry.price !== null && (
                              <span className="ov-mono-xs ov-text-primary">
                                XAU {entry.price.toFixed(2)}
                              </span>
                            )}
                            <span
                              className="ov-mono-xs"
                              style={{
                                padding: "1px 6px",
                                borderRadius: "4px",
                                fontWeight: 600,
                                color: actionColor,
                                background: "rgba(255,255,255,0.05)",
                              }}
                            >
                              {entry.action}
                            </span>
                            {entry.regime && (
                              <span
                                className="ov-mono-xs"
                                style={{
                                  padding: "1px 6px",
                                  borderRadius: "4px",
                                  background: "rgba(214, 177, 94, 0.12)",
                                  color: "#e6c97a",
                                }}
                              >
                                {entry.regime}
                              </span>
                            )}
                            {entry.strategy && (
                              <span
                                className="ov-mono-xs"
                                style={{
                                  padding: "1px 6px",
                                  borderRadius: "4px",
                                  background: "rgba(94, 177, 214, 0.14)",
                                  color: "#8ed0f0",
                                }}
                              >
                                {entry.strategy}
                              </span>
                            )}
                            {entry.confidence !== null && (
                              <span
                                className="ov-mono-xs"
                                style={{
                                  padding: "1px 6px",
                                  borderRadius: "4px",
                                  background: "rgba(74, 222, 128, 0.14)",
                                  color: "#86efac",
                                }}
                              >
                                {entry.confidence}%
                              </span>
                            )}
                          </div>
                          <p className="ov-body-md ov-text-secondary" style={{ margin: 0, fontSize: "12.5px" }}>
                            {entry.reason}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                );
              })()}
            </div>
          )}

          {sessionTab === "orders" && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: "16px" }}>
              <div>
                <h4 className="ov-label-sm" style={{ marginBottom: "8px" }}>
                  EXECUTION ORDER INTENTS ({active.recent_intents.length})
                </h4>
                {active.recent_intents.length === 0 ? (
                  <p className="ov-empty-msg">No orders submitted yet in this session.</p>
                ) : (
                  <div className="aq-log-list">
                    {active.recent_intents.slice(0, 12).map((intent) => (
                      <div key={intent.id} className="aq-log-row">
                        <span className="aq-log-time">#{intent.id}</span>
                        <span className="aq-log-text">
                          <strong>{intent.kind.toUpperCase()}</strong> · {intent.status}
                          {intent.mt5_order_ticket ? ` (MT5 #${intent.mt5_order_ticket})` : ""}
                          {intent.mt5_retcode ? ` [rc ${intent.mt5_retcode}]` : ""}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h4 className="ov-label-sm" style={{ marginBottom: "8px" }}>
                  CONFIRMED MT5 BROKER DEALS ({active.recent_deals.length})
                </h4>
                {active.recent_deals.length === 0 ? (
                  <p className="ov-empty-msg">No closed MT5 deals recorded yet.</p>
                ) : (
                  <div className="aq-log-list">
                    {active.recent_deals.slice(0, 12).map((deal) => (
                      <div key={deal.id} className="aq-log-row">
                        <span className="aq-log-time">#{deal.deal_ticket}</span>
                        <span className="aq-log-text">
                          {deal.entry_type} {deal.side} {deal.volume} @ {deal.price.toFixed(2)} · Net{" "}
                          <strong className={deal.net >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                            {fmtSignedMoney(deal.net, currency)}
                          </strong>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </article>
      )}
    </section>
  );
}
