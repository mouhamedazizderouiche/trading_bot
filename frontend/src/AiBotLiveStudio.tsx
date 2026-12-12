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
  const [showDisclosure, setShowDisclosure] = useState(false);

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

  const dailyUsedPct =
    state?.daily_risk && state.daily_risk.daily_loss_limit > 0
      ? Math.min(
          100,
          Math.max(
            0,
            Math.round(
              ((state.daily_risk.daily_loss_limit - state.daily_risk.remaining_allowance) /
                state.daily_risk.daily_loss_limit) *
                100,
            ),
          ),
        )
      : 0;

  return (
    <section className="ov-page-stack bot26-page" aria-label="Autonomous Gold Trading Bot">
      {/* 1. COMPACT 2026 3D HERO HEADER + 4-CARD KPI STRIP */}
      <div className="bot26-hero-shell">
        <div className="bot26-hero-bar">
          <div className="bot26-hero-id">
            <img src="/auto-bot-core-3d.jpg" alt="" className="bot26-core-img" aria-hidden="true" />
            <div>
              <div className="bot26-title-line">
                <h2>Auto-Trade Bot</h2>
                <span className={`ov26-feed-badge ${acct?.bridge_online ? "is-live" : "is-stale"}`}>
                  {acct?.bridge_online ? `MT5 ${acct.trade_mode} · #${acct.login}` : "MT5 OFFLINE"}
                </span>
                {active && (
                  <span className="ov26-demo-pill">
                    <span className="ov-dot ov-bg-positive" />
                    RUNNING · {fmtCountdown(active.seconds_remaining)}
                  </span>
                )}
              </div>
              <span className="ov26-muted-xs">
                {acct ? `${acct.server} · 1:${acct.leverage} · ${acct.margin_mode.toUpperCase()}` : "Open MT5 Demo to connect"}
              </span>
            </div>
          </div>

          <button
            type="button"
            className="secondary-button bot26-disclosure-toggle"
            onClick={() => setShowDisclosure((v) => !v)}
          >
            {showDisclosure ? "Hide Risk Info" : "Risk Info"}
          </button>
        </div>

        <div className="bot26-kpi-grid">
          <article className="ov26-kpi-card ov26-glow-gold">
            <div className="ov26-kpi-head">
              <img src="/gold-bars-3d.jpg" alt="" className="ov26-kpi-3d-thumb" aria-hidden="true" />
              <span className="ov26-kpi-label">Gold Spot</span>
              <span className={`bot26-mini-pill ${quote?.fresh ? "is-ok" : "is-warn"}`}>
                {quote?.fresh ? "LIVE" : "STALE"}
              </span>
            </div>
            <div className="ov26-kpi-val">{quote ? `$${quote.mid.toFixed(2)}` : "—"}</div>
            <span className="ov26-kpi-sub">
              {quote ? `Bid ${quote.bid.toFixed(2)} · Ask ${quote.ask.toFixed(2)}` : "Awaiting tick"}
            </span>
          </article>

          <article className="ov26-kpi-card ov26-glow-blue">
            <div className="ov26-kpi-head">
              <img src="/mt5-engine-3d.jpg" alt="" className="ov26-kpi-3d-thumb" aria-hidden="true" />
              <span className="ov26-kpi-label">MT5 Balance</span>
            </div>
            <div className="ov26-kpi-val">
              {acct ? fmtMoney(acct.balance, acct.currency) : "—"}
            </div>
            <span className="ov26-kpi-sub">
              {acct ? `Equity ${fmtMoney(acct.equity, acct.currency)}` : "Bridge offline"}
            </span>
          </article>

          <article className="ov26-kpi-card ov26-glow-gold">
            <div className="ov26-kpi-head">
              <span className="ov26-3d-icon is-gold">
                <span className="material-symbols-outlined" aria-hidden="true">account_balance_wallet</span>
              </span>
              <span className="ov26-kpi-label">Session Budget</span>
              <span className="bot26-mini-pill is-gold">{active ? active.state : "READY"}</span>
            </div>
            <div className="ov26-kpi-val">
              {active ? fmtMoney(active.remaining_budget, currency) : fmtMoney(budgetAmount, currency)}
            </div>
            <span className="ov26-kpi-sub">
              {active ? `Cap ${fmtMoney(active.budget_amount, currency)}` : `Min 100 ${currency}`}
            </span>
          </article>

          <article className="ov26-kpi-card ov26-glow-emerald">
            <div className="ov26-kpi-head">
              <span className="ov26-3d-icon is-emerald">
                <span className="material-symbols-outlined" aria-hidden="true">trending_up</span>
              </span>
              <span className="ov26-kpi-label">Session P&amp;L</span>
              <span className="bot26-mini-pill is-ok">
                {active ? `${active.net_pnl_pct >= 0 ? "+" : ""}${active.net_pnl_pct.toFixed(2)}%` : "IDLE"}
              </span>
            </div>
            <div
              className={`ov26-kpi-val ${
                active ? (active.net_pnl > 0 ? "is-pos" : active.net_pnl < 0 ? "is-neg" : "") : ""
              }`}
            >
              {active ? fmtSignedMoney(active.net_pnl, currency) : `0.00 ${currency}`}
            </div>
            <span className="ov26-kpi-sub">
              {active
                ? `Float ${fmtSignedMoney(active.floating_pnl, currency)}`
                : "Broker-verified"}
            </span>
          </article>
        </div>
      </div>

      {error && (
        <div className="ov-panel bot26-alert is-error" role="alert">
          <span className="ov-text-negative">{error}</span>
        </div>
      )}
      {notice && (
        <div className="ov-panel bot26-alert is-ok" role="status">
          <span className="ov-text-positive">{notice}</span>
        </div>
      )}

      {/* 2. COMPACT SIDE-BY-SIDE SAFETY STRIP (DAILY CAP + NEWS GUARD) */}
      {(state?.daily_risk || state?.news_blackout) && (
        <div className="bot26-guards-grid">
          {state?.daily_risk && (
            <article className="ov26-glass-card bot26-guard-card" aria-label="Account Daily Risk Cap">
              <div className="bot26-guard-top">
                <div className="ov26-card-title-group">
                  <img src="/risk-shield-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
                  <div>
                    <strong>Daily Loss Cap</strong>
                    <span className="ov26-muted-xs">
                      {fmtMoney(state.daily_risk.remaining_allowance, state.daily_risk.currency)} / {fmtMoney(state.daily_risk.daily_loss_limit, state.daily_risk.currency)} left
                    </span>
                  </div>
                </div>
                <span className={`ov26-act-badge ${state.daily_risk.is_locked ? "is-stale" : "is-ok"}`}>
                  {state.daily_risk.is_locked ? "LOCKED" : "ACTIVE"}
                </span>
              </div>
              <div className="ov26-progress-row">
                <div className="ov26-progress-track is-emerald">
                  <div className="ov26-progress-fill is-emerald" style={{ width: `${Math.max(6, dailyUsedPct)}%` }} />
                </div>
                <span className="ov26-progress-pct">{dailyUsedPct}%</span>
              </div>
              {state.daily_risk.is_locked && state.daily_risk.lock_reason && (
                <p className="ov-mono-xs ov-text-negative" style={{ margin: "6px 0 0" }}>
                  {state.daily_risk.lock_reason}
                </p>
              )}
            </article>
          )}

          {state?.news_blackout && (
            <article className="ov26-glass-card bot26-guard-card" aria-label="USD High-Impact News Blackout Guard">
              <div className="bot26-guard-top">
                <div className="ov26-card-title-group">
                  <span className="ov26-3d-icon is-blue">
                    <span className="material-symbols-outlined" aria-hidden="true">newspaper</span>
                  </span>
                  <div>
                    <strong>USD News Guard</strong>
                    <span className="ov26-muted-xs">
                      {state.news_blackout.next_event
                        ? `Next: ${state.news_blackout.next_event.title}`
                        : `Window -${state.news_blackout.before_minutes}m/+${state.news_blackout.after_minutes}m`}
                    </span>
                  </div>
                </div>
                <span className={`ov26-act-badge ${state.news_blackout.is_blocked ? "is-stale" : "is-ok"}`}>
                  {state.news_blackout.is_blocked ? "BLOCKED" : "CLEAR"}
                </span>
              </div>
              {state.news_blackout.is_blocked && state.news_blackout.reason && (
                <p className="ov-mono-xs ov-text-negative" style={{ margin: "6px 0 0" }}>
                  {state.news_blackout.reason}
                </p>
              )}
            </article>
          )}
        </div>
      )}

      {showDisclosure && <StrategyDisclosurePanel />}

      {/* 3. CLEAN LAUNCH DECK OR LIVE SESSION WORKSPACE */}
      {!active ? (
        <div className="bot26-setup-grid">
          <article className="ov26-glass-card bot26-setup-card">
            <header className="ov26-card-head">
              <div className="ov26-card-title-group">
                <img src="/ai-strategy-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
                <h2>Configure Session</h2>
              </div>
              <span className="ov26-muted-xs">Auto-closes when timer ends</span>
            </header>

            <div className="bot26-form-grid">
              {/* Budget */}
              <div className="bot26-field">
                <label className="ov-label-sm" htmlFor="auto-budget-input">
                  1. BUDGET ({currency})
                </label>
                <input
                  id="auto-budget-input"
                  type="number"
                  min={100}
                  step={10}
                  value={budgetAmount}
                  onChange={(e) => setBudgetAmount(Math.max(100, Number(e.target.value) || 100))}
                  className="aq-chat-input bot26-input"
                />
                <div className="bot26-pill-row">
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
                      ${preset}
                    </button>
                  ))}
                </div>
              </div>

              {/* Duration */}
              <div className="bot26-field">
                <label className="ov-label-sm" htmlFor="auto-duration-input">
                  2. DURATION (MIN)
                </label>
                <input
                  id="auto-duration-input"
                  type="number"
                  min={5}
                  max={1440}
                  step={5}
                  value={durationMinutes}
                  onChange={(e) => setDurationMinutes(Math.max(5, Math.min(1440, Number(e.target.value) || 60)))}
                  className="aq-chat-input bot26-input"
                />
                <div className="bot26-pill-row">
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
              <div className="bot26-field">
                <span className="ov-label-sm">3. RISK LEVEL</span>
                <div className="bot26-pill-row">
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
                  <span className="ov26-muted-xs">
                    {selectedProfileObj.risk_per_trade_pct}% / trade · Max loss {selectedProfileObj.max_session_loss_pct}% ({fmtMoney((budgetAmount * selectedProfileObj.max_session_loss_pct) / 100, currency)})
                  </span>
                )}
              </div>

              {/* Strategy Mode */}
              <div className="bot26-field">
                <span className="ov-label-sm">4. STRATEGY</span>
                <div className="bot26-pill-row">
                  <button
                    type="button"
                    className={`ov-tf-btn ${strategyMode === "adaptive_ai" ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setStrategyMode("adaptive_ai");
                    }}
                  >
                    Adaptive AI
                  </button>
                  <button
                    type="button"
                    className={`ov-tf-btn ${strategyMode === "trend_3tf" ? "active" : ""}`}
                    onClick={() => {
                      playUiClick(readSoundEnabled());
                      setStrategyMode("trend_3tf");
                    }}
                  >
                    3-TF Baseline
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
                      Fast Scalp
                    </button>
                  )}
                </div>
                <span className="ov26-muted-xs">
                  {strategyMode === "adaptive_ai"
                    ? "Auto-switches 6 XAUUSD strategies + trailing stop"
                    : "London/NY session guard + broker SL/TP"}
                </span>
              </div>
            </div>

            <label className="bot26-consent">
              <input
                type="checkbox"
                checked={consentChecked}
                onChange={(e) => setConsentChecked(e.target.checked)}
              />
              <span>
                I approve autonomous MT5 Demo trading &amp; auto-close at session end (risk is estimated).
              </span>
            </label>

            <button
              type="button"
              className="login-button bot26-launch-btn"
              disabled={busy || loading || !acct?.bridge_online || !consentChecked || Boolean(state?.daily_risk?.is_locked)}
              onClick={() => void handleStartSession()}
            >
              {busy
                ? "Starting Bot..."
                : state?.daily_risk?.is_locked
                  ? "Daily Loss Lock Active"
                  : !acct?.bridge_online
                    ? "Connect MT5 Bridge First"
                    : `Start Auto-Trade Bot · $${budgetAmount} · ${durationMinutes}m`}
            </button>
          </article>

          {/* Right: 3D Launch Summary Card */}
          <aside className="ov26-glass-card bot26-summary-card">
            <img src="/auto-bot-core-3d.jpg" alt="" className="bot26-summary-3d" aria-hidden="true" />
            <h3>Session Summary</h3>
            <div className="bot26-summary-rows">
              <div><span>Pair</span><strong>XAUUSD</strong></div>
              <div><span>Budget</span><strong>{fmtMoney(budgetAmount, currency)}</strong></div>
              <div><span>Duration</span><strong>{durationMinutes} min</strong></div>
              <div><span>Risk</span><strong style={{ textTransform: "capitalize" }}>{riskProfile}</strong></div>
              <div><span>Engine</span><strong>{strategyMode === "adaptive_ai" ? "Adaptive AI" : strategyMode}</strong></div>
              <div><span>End Policy</span><strong className="is-pos">Auto Close All</strong></div>
            </div>
          </aside>
        </div>
      ) : (
        <article className="ov26-glass-card bot26-live-card">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <img src="/mt5-engine-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
              <h2>Session #{active.id} · {active.state}</h2>
              <span className="ov26-demo-pill">{fmtCountdown(active.seconds_remaining)}</span>
            </div>

            <div className="bot26-stop-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={busy || active.state === "CLOSING"}
                onClick={() => void handleStopSession(false)}
              >
                Stop Bot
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
          </header>

          {confirmEmergency && (
            <div role="dialog" aria-label="Confirm Emergency Stop" className="bot26-emergency-box">
              <p>
                <strong>Emergency Stop?</strong> Closes all Session #{active.id} MT5 positions immediately.
              </p>
              <div className="bot26-pill-row">
                <button
                  type="button"
                  className="aq-btn-danger-outline"
                  disabled={busy}
                  onClick={() => void handleStopSession(true)}
                >
                  Confirm Stop
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => setConfirmEmergency(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {active.live_evaluation && (
            <div className="bot26-signal-strip">
              <span className="bot26-mini-pill is-gold">{active.live_evaluation.action}</span>
              {active.live_evaluation.regime && (
                <span className="bot26-mini-pill">{active.live_evaluation.regime}</span>
              )}
              {active.live_evaluation.selected_strategy && active.live_evaluation.selected_strategy !== "none" && (
                <span className="bot26-mini-pill">{active.live_evaluation.selected_strategy}</span>
              )}
              {typeof active.live_evaluation.confidence === "number" && (
                <span className="bot26-mini-pill is-ok">{active.live_evaluation.confidence}%</span>
              )}
              <span className="ov26-muted-xs">{active.live_evaluation.reason}</span>
            </div>
          )}

          <div className="bot26-tabs-bar">
            <div className="cs-subnav">
              <button
                type="button"
                className={`cs-subnav-btn ${sessionTab === "positions" ? "is-active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("positions");
                }}
              >
                Positions ({active.open_positions.length})
              </button>
              <button
                type="button"
                className={`cs-subnav-btn ${sessionTab === "ai_log" ? "is-active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("ai_log");
                }}
              >
                AI Log ({aiDecisionLog.length})
              </button>
              <button
                type="button"
                className={`cs-subnav-btn ${sessionTab === "orders" ? "is-active" : ""}`}
                onClick={() => {
                  playUiClick(readSoundEnabled());
                  setSessionTab("orders");
                }}
              >
                Deals ({active.recent_intents.length + active.recent_deals.length})
              </button>
            </div>
            <span className="ov26-muted-xs">Magic #{active.magic_number} · {active.risk_profile}</span>
          </div>

          {sessionTab === "positions" && (
            active.open_positions.length === 0 ? (
              <p className="ov-empty-msg">No open positions · Monitoring XAUUSD live.</p>
            ) : (
              <div className="mdt-table-wrap">
                <table className="mdt-table" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Ticket</th>
                      <th>Side</th>
                      <th>Lots</th>
                      <th>Entry</th>
                      <th>Now</th>
                      <th>SL</th>
                      <th>TP</th>
                      <th>P&amp;L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {active.open_positions.map((pos) => {
                      const pnl = Number(pos.profit) + Number(pos.swap);
                      return (
                        <tr key={pos.ticket}>
                          <td>#{pos.ticket}</td>
                          <td className={pos.side === "BUY" ? "is-pos" : "is-neg"}>{pos.side}</td>
                          <td>{pos.volume}</td>
                          <td>{Number(pos.price_open).toFixed(2)}</td>
                          <td>{Number(pos.price_current).toFixed(2)}</td>
                          <td>{Number(pos.sl) > 0 ? Number(pos.sl).toFixed(2) : "—"}</td>
                          <td>{Number(pos.tp) > 0 ? Number(pos.tp).toFixed(2) : "—"}</td>
                          <td className={pnl >= 0 ? "is-pos" : "is-neg"}>{fmtSignedMoney(pnl, currency)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )
          )}

          {sessionTab === "ai_log" && (
            <div>
              <div className="bot26-pill-row" style={{ marginBottom: "10px" }}>
                <button
                  type="button"
                  className={`ov-tf-btn ${aiLogFilter === "all" ? "active" : ""}`}
                  onClick={() => setAiLogFilter("all")}
                >
                  All ({aiDecisionLog.length})
                </button>
                <button
                  type="button"
                  className={`ov-tf-btn ${aiLogFilter === "signals" ? "active" : ""}`}
                  onClick={() => setAiLogFilter("signals")}
                >
                  Signals Only
                </button>
                {aiDecisionLog.length > 0 && (
                  <button type="button" className="secondary-button" onClick={() => setAiDecisionLog([])}>
                    Clear
                  </button>
                )}
              </div>

              {(() => {
                const filtered =
                  aiLogFilter === "signals"
                    ? aiDecisionLog.filter((e) => e.action === "BUY" || e.action === "SELL")
                    : aiDecisionLog;
                if (filtered.length === 0) {
                  return <p className="ov-empty-msg">Waiting for AI ticks...</p>;
                }
                return (
                  <div className="bot26-log-scroll">
                    {filtered.map((entry) => (
                      <div key={entry.id} className="bot26-log-item">
                        <span className="ov-mono-xs ov-text-secondary">{entry.ts}</span>
                        <span className={`bot26-mini-pill ${entry.action === "BUY" ? "is-ok" : entry.action === "SELL" ? "is-warn" : "is-gold"}`}>
                          {entry.action}
                        </span>
                        {entry.price !== null && <span className="ov-mono-xs">${entry.price.toFixed(2)}</span>}
                        <span className="ov26-muted-xs">{entry.reason}</span>
                      </div>
                    ))}
                  </div>
                );
              })()}
            </div>
          )}

          {sessionTab === "orders" && (
            <div className="bot26-orders-grid">
              <div>
                <h4 className="ov-label-sm">ORDER INTENTS ({active.recent_intents.length})</h4>
                {active.recent_intents.length === 0 ? (
                  <p className="ov-empty-msg">No orders yet.</p>
                ) : (
                  <div className="aq-log-list">
                    {active.recent_intents.slice(0, 10).map((intent) => (
                      <div key={intent.id} className="aq-log-row">
                        <span className="aq-log-time">#{intent.id}</span>
                        <span className="aq-log-text">
                          <strong>{intent.kind.toUpperCase()}</strong> · {intent.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h4 className="ov-label-sm">BROKER DEALS ({active.recent_deals.length})</h4>
                {active.recent_deals.length === 0 ? (
                  <p className="ov-empty-msg">No closed deals yet.</p>
                ) : (
                  <div className="aq-log-list">
                    {active.recent_deals.slice(0, 10).map((deal) => (
                      <div key={deal.id} className="aq-log-row">
                        <span className="aq-log-time">#{deal.deal_ticket}</span>
                        <span className="aq-log-text">
                          {deal.side} {deal.volume} @ {deal.price.toFixed(2)} ·{" "}
                          <strong className={deal.net >= 0 ? "is-pos" : "is-neg"}>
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
