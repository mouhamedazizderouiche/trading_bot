import { useCallback, useEffect, useMemo, useState } from "react";
import { playAnalysisChime, playLevelPlotPing, playUiClick, readSoundEnabled } from "./soundEffects";

type MT5Position = {
  ticket: number;
  symbol: string;
  side: "BUY" | "SELL";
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

type MT5Account = {
  login: number;
  server: string;
  trade_mode: string;
  currency: string;
  leverage: number;
  balance: number;
  equity: number;
  margin: number;
  margin_free: number;
  profit: number;
  open_positions: MT5Position[];
  reported_at: string | null;
  age_seconds: number | null;
  is_fresh: boolean;
  source: string;
};

type RuleCheck = {
  id: string;
  rule: string;
  status: "PASS" | "BLOCK" | "WAIT" | "STALE" | "UNAVAILABLE";
  observed: string;
  requirement: string;
  source: string;
  timestamp_utc: string | null;
};

type H4Candle = {
  id: number;
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
};

type TradingSession = {
  id: number;
  mode: string;
  risk_profile: string;
  budget_usd: number;
  risk_per_trade_pct: number;
  max_session_loss_pct: number;
  state: string;
  kill_flag: boolean;
  remaining_seconds: number;
  end_reason: string | null;
};

type LiveState = {
  mt5_account: MT5Account | null;
  active_session: TradingSession | null;
  latest_session: TradingSession | null;
  rule_checks: RuleCheck[];
  s3e_live: {
    signal: string;
    reason: string;
    latest_h4_timestamp?: string;
    latest_d1_timestamp?: string;
    ai_win_probability: number | null;
    ai_threshold: number;
    ai_approved: boolean;
    metrics: {
      h4_close: number;
      h4_donchian20_high: number;
      h4_atr14: number;
      h4_rsi14: number;
      d1_close: number;
      d1_ema20: number;
      d1_trend_bullish: boolean;
      suggested_stop_loss: number;
      initial_risk_pts: number;
    } | null;
  };
  h4_candles: H4Candle[];
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

function fmtCountdown(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m ${String(s).padStart(2, "0")}s`;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function fmtUtc(iso: string | null | undefined): string {
  if (!iso) return "Unavailable";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function fmtMoney(val: number | null | undefined, currency = "USD"): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "Unavailable";
  return `${currency} ${val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function AiBotLiveStudio({ authenticatedFetch }: Props) {
  const [state, setState] = useState<LiveState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Session Configuration (strictly LIVE_MT5 demo paper session — zero fake replay)
  const [riskProfile, setRiskProfile] = useState<"Conservative" | "Balanced" | "Aggressive" | "Custom">("Balanced");
  const [budgetUsd, setBudgetUsd] = useState(10000);
  const [durationMin, setDurationMin] = useState(60);
  const [riskPct, setRiskPct] = useState(1.0);
  const [maxLossPct, setMaxLossPct] = useState(3.0);

  const loadState = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const resp = await authenticatedFetch("/api/v1/sessions/live-state");
        if (!resp.ok) throw new Error(`Unable to load live MT5 session state (HTTP ${resp.status}).`);
        const json = (await resp.json()) as LiveState;
        setState(json);
        if (!silent) setError("");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Live session state unavailable.");
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [authenticatedFetch],
  );

  useEffect(() => {
    void loadState(false);
  }, [loadState]);

  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void loadState(true);
      }
    }, 5000);
    return () => window.clearInterval(id);
  }, [loadState]);

  function handleProfileChange(next: "Conservative" | "Balanced" | "Aggressive" | "Custom") {
    setRiskProfile(next);
    if (next === "Conservative") {
      setRiskPct(0.5);
      setMaxLossPct(2.0);
    } else if (next === "Balanced") {
      setRiskPct(1.0);
      setMaxLossPct(3.0);
    } else if (next === "Aggressive") {
      setRiskPct(1.5);
      setMaxLossPct(5.0);
    }
    playUiClick(readSoundEnabled());
  }

  async function handleStartSession() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          risk_profile: riskProfile,
          budget_usd: budgetUsd,
          duration_minutes: durationMin,
          risk_per_trade_pct: riskPct,
          max_session_loss_pct: maxLossPct,
          consent_acknowledged: true,
        }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Failed to start session (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as LiveState;
      setState(json);
      setNotice(`Started LIVE_MT5 demo session #${json.active_session?.id ?? ""}.`);
      playAnalysisChime(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStopSession(emergency: boolean) {
    if (!state?.active_session) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const url = emergency
        ? `/api/v1/sessions/${state.active_session.id}/emergency-stop`
        : `/api/v1/sessions/${state.active_session.id}/stop`;
      const resp = await authenticatedFetch(url, { method: "POST" });
      if (!resp.ok) throw new Error(`Stop request failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as LiveState;
      setState(json);
      setNotice(emergency ? "Emergency Stop executed: kill flag set & positions closed." : "Session stopped cleanly.");
      playLevelPlotPing(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleManualEvaluate() {
    setBusy(true);
    setError("");
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/tick", { method: "POST" });
      if (!resp.ok) throw new Error(`Evaluation tick failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as { state: LiveState };
      setState(json.state);
      playUiClick(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed.");
    } finally {
      setBusy(false);
    }
  }

  const acct = state?.mt5_account ?? null;
  const active = state?.active_session ?? null;
  const metrics = state?.s3e_live.metrics ?? null;
  const candles = state?.h4_candles ?? [];

  const h4Chart = useMemo(() => {
    if (candles.length === 0) return null;
    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    if (metrics) {
      highs.push(metrics.h4_donchian20_high);
      lows.push(metrics.suggested_stop_loss);
    }
    const minP = Math.min(...lows);
    const maxP = Math.max(...highs);
    const pad = Math.max((maxP - minP) * 0.08, 2);
    const lo = minP - pad;
    const hi = maxP + pad;
    const W = 580;
    const H = 220;
    const plotW = 510;
    const y = (p: number) => 16 + ((hi - p) / Math.max(hi - lo, 0.01)) * (H - 36);
    const slot = plotW / candles.length;
    const bw = Math.max(3, Math.min(9, slot * 0.6));
    return { W, H, plotW, y, slot, bw };
  }, [candles, metrics]);

  return (
    <section className="ov-panel abs-root" aria-label="Live MT5 Account & S3-E Strategy Execution Monitor">
      {/* 1. REAL MT5 BROKER ACCOUNT TELEMETRY (NO STATIC FALLBACKS) */}
      <header className="ov-panel-header">
        <div className="ov-title-row">
          <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
            account_balance
          </span>
          <h2 className="ov-panel-title">Live MT5 Broker Account &amp; AI Rule Monitor</h2>
          <span className={`bsi-state-pill ${acct?.is_fresh ? "is-running" : "is-idle"}`}>
            <span className={`ov-dot ${acct?.is_fresh ? "ov-bg-positive" : "ov-bg-warning"}`} />
            {acct
              ? `${acct.server} · ${acct.trade_mode} · ${acct.is_fresh ? `LIVE (${acct.age_seconds}s ago)` : `STALE (${acct.age_seconds}s ago)`}`
              : "MT5 ACCOUNT UNAVAILABLE (BRIDGE OFFLINE)"}
          </span>
        </div>

        <button
          type="button"
          className="ov-icon-btn"
          aria-label="Refresh live MT5 state"
          onClick={() => void loadState(false)}
          disabled={loading}
        >
          <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">refresh</span>
        </button>
      </header>

      <div className="abs-balance-strip">
        <div className="abs-bal-card is-primary">
          <span className="ov-label-sm">MT5 BROKER BALANCE</span>
          <strong className="abs-bal-big">
            {acct ? fmtMoney(acct.balance, acct.currency) : "Unavailable"}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {acct ? `Login #${acct.login} · 1:${acct.leverage} · Source: ${acct.source}` : "No verified MT5 snapshot"}
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">MT5 BROKER EQUITY</span>
          <strong className="abs-bal-med ov-text-primary">
            {acct ? fmtMoney(acct.equity, acct.currency) : "Unavailable"}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            Floating P&amp;L:{" "}
            {acct ? (
              <strong className={acct.profit >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                {acct.profit >= 0 ? "+" : ""}
                {fmtMoney(acct.profit, acct.currency)}
              </strong>
            ) : (
              "Unavailable"
            )}
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">MT5 FREE MARGIN &amp; POSITIONS</span>
          <strong className="abs-bal-med ov-text-gold">
            {acct ? fmtMoney(acct.margin_free, acct.currency) : "Unavailable"}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {acct ? `${acct.open_positions.length} open MT5 positions · Margin used: ${fmtMoney(acct.margin, acct.currency)}` : "Waiting for MT5 bridge"}
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">EXECUTION SESSION STATUS</span>
          <strong className={`abs-bal-med ${active ? "ov-text-positive" : "ov-text-secondary"}`}>
            {active ? `RUNNING #${active.id} · ${fmtCountdown(active.remaining_seconds)}` : "IDLE (NO ACTIVE SESSION)"}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {active
              ? `Budget $${active.budget_usd.toLocaleString()} · Risk ${active.risk_per_trade_pct}% · Max Loss ${active.max_session_loss_pct}%`
              : "Strictly Read-Only Demo Paper Scope"}
          </span>
        </div>
      </div>

      {/* 2. LIVE SESSION CONTROLS (CUSTOM BUDGET / TIME / RISK / MAX LOSS) */}
      <div className="abs-config-bar">
        <div className="abs-config-grid rlm-config-grid">
          <label className="abs-field">
            <span className="ov-label-sm">RISK PROFILE</span>
            <select
              className="mdt-select"
              value={riskProfile}
              onChange={(e) => handleProfileChange(e.target.value as "Conservative" | "Balanced" | "Aggressive" | "Custom")}
              disabled={Boolean(active)}
            >
              <option value="Conservative">Conservative (0.5% / 2% max)</option>
              <option value="Balanced">Balanced (1.0% / 3% max)</option>
              <option value="Aggressive">Aggressive (1.5% / 5% max)</option>
              <option value="Custom">Custom Parameters</option>
            </select>
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">SESSION BUDGET (USD)</span>
            <input
              type="number"
              min={500}
              step={500}
              className="mdt-input"
              value={budgetUsd}
              onChange={(e) => setBudgetUsd(Math.max(500, Number(e.target.value) || 10000))}
              disabled={Boolean(active)}
            />
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">DURATION (MIN)</span>
            <input
              type="number"
              min={1}
              max={1440}
              className="mdt-input"
              value={durationMin}
              onChange={(e) => setDurationMin(Math.max(1, Math.min(1440, Number(e.target.value) || 60)))}
              disabled={Boolean(active)}
            />
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">RISK / TRADE (%)</span>
            <input
              type="number"
              min={0.1}
              max={5}
              step={0.25}
              className="mdt-input"
              value={riskPct}
              onChange={(e) => {
                setRiskProfile("Custom");
                setRiskPct(Math.max(0.1, Math.min(5, Number(e.target.value) || 1)));
              }}
              disabled={Boolean(active)}
            />
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">MAX SESSION LOSS (%)</span>
            <input
              type="number"
              min={0.5}
              max={20}
              step={0.5}
              className="mdt-input"
              value={maxLossPct}
              onChange={(e) => {
                setRiskProfile("Custom");
                setMaxLossPct(Math.max(0.5, Math.min(20, Number(e.target.value) || 3)));
              }}
              disabled={Boolean(active)}
            />
          </label>
        </div>

        <div className="abs-config-actions">
          {!active ? (
            <button
              type="button"
              className="mdt-analyze-btn abs-start-btn"
              onClick={() => void handleStartSession()}
              disabled={busy || loading}
            >
              <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">play_arrow</span>
              <span>{busy ? "Starting..." : "Start Live MT5 Session"}</span>
            </button>
          ) : (
            <>
              <button type="button" className="ov-sma-btn active" onClick={() => void handleManualEvaluate()} disabled={busy}>
                Evaluate Now
              </button>
              <button type="button" className="aq-btn-neutral" onClick={() => void handleStopSession(false)} disabled={busy}>
                Stop Bot
              </button>
              <button type="button" className="aq-btn-danger-outline" onClick={() => void handleStopSession(true)} disabled={busy}>
                Emergency Stop
              </button>
            </>
          )}
        </div>
      </div>

      {error && <p className="ov-empty-msg ov-text-negative" role="status">{error}</p>}
      {notice && <p className="ov-mono-xs ov-text-positive" role="status">{notice}</p>}

      {/* 3. REAL RULE-BY-RULE PASS/BLOCK/WAIT MATRIX + LIVE MT5 H4 CHART */}
      <div className="rlm-split-grid">
        {/* Left: Real Rule-by-Rule Evaluation Checklist (exact source + UTC timestamp) */}
        <div className="s3e-box">
          <div className="s3e-box-head">
            <span className="ov-body-medium ov-text-primary">
              Real-Time S3-E Rule Evaluation Checklist
            </span>
            <span className={`s3e-signal-badge ${state?.s3e_live.signal === "BUY_TRIGGER" ? "s3e-badge-buy" : "s3e-badge-cash"}`}>
              {state?.s3e_live.signal ?? "LOADING"}
            </span>
          </div>

          <p className="s3e-reason">{state?.s3e_live.reason ?? "Loading real MT5 candle evaluation..."}</p>

          <div className="rlm-rule-list">
            {(state?.rule_checks ?? []).map((chk) => (
              <div key={chk.id} className={`rlm-rule-row status-${chk.status.toLowerCase()}`}>
                <div className="rlm-rule-top">
                  <span className={`rlm-pill pill-${chk.status.toLowerCase()}`}>{chk.status}</span>
                  <strong className="rlm-rule-name">{chk.rule}</strong>
                </div>
                <div className="rlm-rule-obs">{chk.observed}</div>
                <div className="rlm-rule-meta">
                  <span>Req: {chk.requirement}</span>
                  <span>Source: {chk.source}</span>
                  <span>UTC: {fmtUtc(chk.timestamp_utc)}</span>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Right: Real Completed MT5 H4 Candlestick Chart (Zero Synthetic Bars) */}
        <div className="s3e-box">
          <div className="s3e-box-head">
            <span className="ov-body-medium ov-text-primary">
              Verified MT5 Completed H4 Candles ({candles.length} bars)
            </span>
            <span className="ov-mono-xs ov-text-secondary">
              Latest H4: {fmtUtc(state?.s3e_live.latest_h4_timestamp)}
            </span>
          </div>

          {h4Chart ? (
            <svg viewBox={`0 0 ${h4Chart.W} ${h4Chart.H}`} className="abs-svg-chart" role="img" aria-label="Real MT5 H4 candlestick chart with Donchian20 and ATR Stop levels">
              {metrics && (
                <>
                  <line x1="6" x2={h4Chart.plotW} y1={h4Chart.y(metrics.h4_donchian20_high)} y2={h4Chart.y(metrics.h4_donchian20_high)} stroke="#D6B15E" strokeDasharray="4 4" strokeWidth="1.3" />
                  <text x={h4Chart.plotW + 4} y={h4Chart.y(metrics.h4_donchian20_high) + 4} fill="#D6B15E" fontSize="10" fontFamily="IBM Plex Mono, monospace">
                    DON20 {metrics.h4_donchian20_high.toFixed(1)}
                  </text>

                  <line x1="6" x2={h4Chart.plotW} y1={h4Chart.y(metrics.suggested_stop_loss)} y2={h4Chart.y(metrics.suggested_stop_loss)} stroke="#F08A8A" strokeDasharray="3 3" strokeWidth="1.2" />
                  <text x={h4Chart.plotW + 4} y={h4Chart.y(metrics.suggested_stop_loss) + 4} fill="#F08A8A" fontSize="10" fontFamily="IBM Plex Mono, monospace">
                    ATR SL {metrics.suggested_stop_loss.toFixed(1)}
                  </text>
                </>
              )}

              {candles.map((c, idx) => {
                const cx = 10 + h4Chart.slot * (idx + 0.5);
                const up = c.close >= c.open;
                const col = up ? "#3FB984" : "#D86C6C";
                const top = Math.min(h4Chart.y(c.open), h4Chart.y(c.close));
                const bh = Math.max(1.5, Math.abs(h4Chart.y(c.open) - h4Chart.y(c.close)));
                return (
                  <g key={c.id}>
                    <line x1={cx} x2={cx} y1={h4Chart.y(c.high)} y2={h4Chart.y(c.low)} stroke={col} strokeWidth="1.2" />
                    <rect x={cx - h4Chart.bw / 2} y={top} width={h4Chart.bw} height={bh} rx="1" fill={col} />
                  </g>
                );
              })}
            </svg>
          ) : (
            <p className="ov-empty-msg">
              No completed MT5 H4 candles available in PostgreSQL (`market_candles`).
            </p>
          )}

          <p className="ov-mono-xs ov-text-secondary" style={{ margin: 0 }}>
            Source: PostgreSQL `market_candles` (`source=mt5`, `is_complete=true`) + `mt5_account_snapshots`. Read-only demo/paper execution only; no live broker orders are submitted.
          </p>
        </div>
      </div>
    </section>
  );
}
