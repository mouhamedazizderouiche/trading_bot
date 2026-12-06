import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  playAnalysisChime,
  playLevelPlotPing,
  playPriceTick,
  playUiClick,
  readSoundEnabled,
} from "./soundEffects";

type ChartCandle = {
  id: number;
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type PaperTrade = {
  id: number;
  side: string;
  status: "OPEN" | "CLOSED";
  entry_price: number;
  stop_loss: number;
  trailing_stop: number;
  initial_risk_pts: number;
  lots: number;
  risk_usd: number;
  entry_time: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  realized_pnl_usd: number | null;
  realized_r: number | null;
  unrealized_pnl_usd: number | null;
  unrealized_r: number | null;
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

type BotTrace = {
  id: number;
  timestamp: string | null;
  stage: string;
  decision: string;
  summary: string;
  payload: Record<string, unknown>;
};

type LiveStudioState = {
  active_session: TradingSession | null;
  latest_session: TradingSession | null;
  chart_candles: ChartCandle[];
  studio_cursor: {
    target: string;
    action: string;
    detail: string;
    mode: string;
    don_high: number | null;
    ema20: number | null;
    rsi14: number | null;
    atr14: number | null;
    ai_prob: number | null;
  };
  portfolio: {
    starting_capital_usd: number;
    equity_usd: number;
    realized_pnl_usd: number;
    unrealized_pnl_usd: number;
    realized_r_total: number;
    closed_trades_count: number;
    win_rate_pct: number;
    profit_factor: number | null;
    mark_bid: number | null;
    mark_ask: number | null;
    open_positions: PaperTrade[];
    closed_trades: PaperTrade[];
  };
  traces: BotTrace[];
};

type CursorCoord = {
  xPct: number;
  yPct: number;
  label: string;
  zone: "CHART" | "AI_BRAIN" | "BTN_BUY" | "BTN_HOLD" | "BTN_TRAIL" | "BTN_CLOSE" | "POSITION";
  clicking: boolean;
};

const CURSOR_SPOTS: Record<CursorCoord["zone"], { xPct: number; yPct: number }> = {
  CHART: { xPct: 30, yPct: 48 },
  AI_BRAIN: { xPct: 74, yPct: 22 },
  BTN_BUY: { xPct: 62, yPct: 56 },
  BTN_HOLD: { xPct: 73, yPct: 56 },
  BTN_TRAIL: { xPct: 83, yPct: 56 },
  BTN_CLOSE: { xPct: 92, yPct: 56 },
  POSITION: { xPct: 76, yPct: 82 },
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

export default function AiBotLiveStudio({ authenticatedFetch }: Props) {
  const [state, setState] = useState<LiveStudioState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Customizable Session Parameters
  const [executionMode, setExecutionMode] = useState<"REPLAY_DEMO" | "LIVE_MT5">("REPLAY_DEMO");
  const [riskProfile, setRiskProfile] = useState<"Conservative" | "Balanced" | "Aggressive" | "Custom">("Balanced");
  const [budgetUsd, setBudgetUsd] = useState(10000);
  const [durationMin, setDurationMin] = useState(30);
  const [riskPct, setRiskPct] = useState(1.0);
  const [maxLossPct, setMaxLossPct] = useState(3.0);

  // Visual AI Cursor + Live Balance Flash + Bottom Drawer
  const [cursor, setCursor] = useState<CursorCoord>({
    xPct: CURSOR_SPOTS.CHART.xPct,
    yPct: CURSOR_SPOTS.CHART.yPct,
    label: "Aurelia AI · Ready",
    zone: "CHART",
    clicking: false,
  });
  const [balanceFlash, setBalanceFlash] = useState<"up" | "down" | null>(null);
  const [drawerTab, setDrawerTab] = useState<"none" | "journal" | "devtools">("journal");
  const prevEquityRef = useRef<number | null>(null);
  const lastTraceIdRef = useRef<number | null>(null);
  const timersRef = useRef<number[]>([]);

  const clearChoreography = useCallback(() => {
    for (const id of timersRef.current) window.clearTimeout(id);
    timersRef.current = [];
  }, []);

  const runCursorChoreography = useCallback(
    (targetAction: string, targetZone: string, detail: string) => {
      clearChoreography();
      const finalZone: CursorCoord["zone"] =
        targetZone === "BTN_BUY" || targetAction === "OPENED"
          ? "BTN_BUY"
          : targetZone === "BTN_CLOSE" || targetAction === "CLOSED"
            ? "BTN_CLOSE"
            : targetZone === "BTN_TRAIL" || targetAction === "TRAIL_UPDATED"
              ? "BTN_TRAIL"
              : "BTN_HOLD";

      const actionVerb =
        finalZone === "BTN_BUY"
          ? "Clicking AUTO BUY!"
          : finalZone === "BTN_CLOSE"
            ? "Clicking AUTO CLOSE!"
            : finalZone === "BTN_TRAIL"
              ? "Raising Trailing Stop!"
              : "Evaluating → HOLD";

      // Step 1: Glide to Chart (Scanning Candles)
      setCursor({ ...CURSOR_SPOTS.CHART, label: "Aurelia AI · Scanning XAUUSD Chart", zone: "CHART", clicking: false });

      // Step 2: Glide to AI Brain (Scoring P(win))
      timersRef.current.push(
        window.setTimeout(() => {
          setCursor({ ...CURSOR_SPOTS.AI_BRAIN, label: "Aurelia AI · Checking AI P(win) & Risk", zone: "AI_BRAIN", clicking: false });
        }, 550),
      );

      // Step 3: Glide to Execution Pad & CLICK target button
      timersRef.current.push(
        window.setTimeout(() => {
          setCursor({ ...CURSOR_SPOTS[finalZone], label: `Aurelia AI · ${actionVerb}`, zone: finalZone, clicking: true });
          const sfx = readSoundEnabled();
          if (finalZone === "BTN_BUY" || finalZone === "BTN_CLOSE") {
            playAnalysisChime(sfx);
          } else if (finalZone === "BTN_TRAIL") {
            playLevelPlotPing(sfx);
          }
        }, 1150),
      );

      // Step 4: Glide to Live Position & Balance card
      timersRef.current.push(
        window.setTimeout(() => {
          setCursor({
            ...CURSOR_SPOTS.POSITION,
            label: `Aurelia AI · ${detail.slice(0, 44)}${detail.length > 44 ? "…" : ""}`,
            zone: "POSITION",
            clicking: false,
          });
        }, 1900),
      );
    },
    [clearChoreography],
  );

  const loadState = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const resp = await authenticatedFetch("/api/v1/sessions/live-state");
        if (!resp.ok) throw new Error(`Studio state unavailable (HTTP ${resp.status}).`);
        const json = (await resp.json()) as LiveStudioState;
        setState(json);

        // Flash balance if equity moved
        const eq = json.portfolio.equity_usd;
        if (prevEquityRef.current !== null && prevEquityRef.current !== eq) {
          const dir = eq > prevEquityRef.current ? "up" : "down";
          setBalanceFlash(dir);
          playPriceTick(readSoundEnabled(), dir);
          window.setTimeout(() => setBalanceFlash(null), 650);
        }
        prevEquityRef.current = eq;

        // Trigger AI Cursor choreography whenever a new bot trace arrives while RUNNING
        const topTrace = json.traces[0];
        if (json.active_session && topTrace && topTrace.id !== lastTraceIdRef.current) {
          lastTraceIdRef.current = topTrace.id;
          runCursorChoreography(
            json.studio_cursor.action,
            json.studio_cursor.target,
            json.studio_cursor.detail,
          );
        }
      } catch (err) {
        if (!silent) setError(err instanceof Error ? err.message : "Failed to load AI Studio.");
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [authenticatedFetch, runCursorChoreography],
  );

  useEffect(() => {
    void loadState(false);
    return () => clearChoreography();
  }, [loadState, clearChoreography]);

  // Poll every 2.5s so live balance, chart, and AI cursor stay fluid
  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void loadState(true);
      }
    }, 2500);
    return () => window.clearInterval(id);
  }, [loadState]);

  function handleProfilePreset(profile: "Conservative" | "Balanced" | "Aggressive" | "Custom") {
    setRiskProfile(profile);
    if (profile === "Conservative") {
      setRiskPct(0.5);
      setMaxLossPct(2.0);
    } else if (profile === "Balanced") {
      setRiskPct(1.0);
      setMaxLossPct(3.0);
    } else if (profile === "Aggressive") {
      setRiskPct(1.5);
      setMaxLossPct(5.0);
    }
    playUiClick(readSoundEnabled());
  }

  async function handleStartBot() {
    setBusy(true);
    setError("");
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
          execution_mode: executionMode,
          consent_acknowledged: true,
        }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Start failed (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as LiveStudioState;
      setState(json);
      if (json.traces[0]) lastTraceIdRef.current = json.traces[0].id;
      runCursorChoreography(json.studio_cursor.action, json.studio_cursor.target, json.studio_cursor.detail);
      playAnalysisChime(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start AI Bot.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStopBot(emergency: boolean) {
    if (!state?.active_session) return;
    setBusy(true);
    setError("");
    try {
      const url = emergency
        ? `/api/v1/sessions/${state.active_session.id}/emergency-stop`
        : `/api/v1/sessions/${state.active_session.id}/stop`;
      const resp = await authenticatedFetch(url, { method: "POST" });
      if (!resp.ok) throw new Error(`Stop failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as LiveStudioState;
      setState(json);
      setCursor({ ...CURSOR_SPOTS.BTN_CLOSE, label: emergency ? "Aurelia AI · EMERGENCY STOP" : "Aurelia AI · Session Stopped", zone: "BTN_CLOSE", clicking: true });
      playLevelPlotPing(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStepNow() {
    setBusy(true);
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/tick", { method: "POST" });
      if (!resp.ok) throw new Error(`Tick failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as { state: LiveStudioState };
      setState(json.state);
      if (json.state.traces[0]) lastTraceIdRef.current = json.state.traces[0].id;
      runCursorChoreography(
        json.state.studio_cursor.action,
        json.state.studio_cursor.target,
        json.state.studio_cursor.detail,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Step failed.");
    } finally {
      setBusy(false);
    }
  }

  const active = state?.active_session ?? null;
  const openPos = state?.portfolio.open_positions[0] ?? null;
  const candles = state?.chart_candles ?? [];
  const sc = state?.studio_cursor;

  // Compute live mini-candlestick SVG inside the Shared-Screen Viewport
  const chartSvg = useMemo(() => {
    if (candles.length === 0) return null;
    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    if (openPos) {
      highs.push(openPos.entry_price + 2 * openPos.initial_risk_pts);
      lows.push(openPos.trailing_stop);
    }
    const minP = Math.min(...lows);
    const maxP = Math.max(...highs);
    const pad = Math.max((maxP - minP) * 0.1, 2);
    const lo = minP - pad;
    const hi = maxP + pad;
    const W = 520;
    const H = 230;
    const plotW = 456;
    const y = (p: number) => 16 + ((hi - p) / Math.max(hi - lo, 0.01)) * (H - 36);
    const slot = plotW / candles.length;
    const bw = Math.max(3, Math.min(9, slot * 0.62));
    return { W, H, plotW, y, slot, bw, lo, hi, latestClose: candles[candles.length - 1].close };
  }, [candles, openPos]);

  return (
    <section className="ov-panel abs-root" aria-label="Aurelia AI Bot Live Visual Dashboard">
      {/* 1. LIVE ACCOUNT BALANCE & AUTONOMOUS STATUS HEADER */}
      <div className="abs-balance-strip">
        <div className={`abs-bal-card is-primary ${balanceFlash === "up" ? "mdt-flash-up" : balanceFlash === "down" ? "mdt-flash-down" : ""}`}>
          <span className="ov-label-sm">LIVE DEMO BALANCE / EQUITY</span>
          <strong className="abs-bal-big">
            ${(state?.portfolio.equity_usd ?? budgetUsd).toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            Budget: ${(active?.budget_usd ?? budgetUsd).toLocaleString()} · Risk: {(active?.risk_per_trade_pct ?? riskPct).toFixed(2)}% / trade
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">UNREALIZED P&amp;L</span>
          <strong className={`abs-bal-med ${(state?.portfolio.unrealized_pnl_usd ?? 0) >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
            {(state?.portfolio.unrealized_pnl_usd ?? 0) >= 0 ? "+" : ""}${(state?.portfolio.unrealized_pnl_usd ?? 0).toFixed(2)}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {openPos ? `${openPos.side} ${openPos.lots.toFixed(2)} lots @ $${openPos.entry_price.toFixed(2)}` : "100% CASH · No Open Trade"}
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">REALIZED P&amp;L</span>
          <strong className={`abs-bal-med ${(state?.portfolio.realized_pnl_usd ?? 0) >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
            {(state?.portfolio.realized_pnl_usd ?? 0) >= 0 ? "+" : ""}${(state?.portfolio.realized_pnl_usd ?? 0).toFixed(2)}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {state?.portfolio.closed_trades_count ?? 0} closed · Win Rate {(state?.portfolio.win_rate_pct ?? 0).toFixed(0)}%
          </span>
        </div>

        <div className="abs-bal-card">
          <span className="ov-label-sm">AI BOT SESSION</span>
          <strong className={`abs-bal-med ${active ? "ov-text-positive" : "ov-text-gold"}`}>
            {active ? `RUNNING · ${fmtCountdown(active.remaining_seconds)}` : "READY / IDLE"}
          </strong>
          <span className="ov-mono-xs ov-text-secondary">
            {active ? `${active.mode === "REPLAY_DEMO" ? "MT5 Replay Demo" : "Live MT5 Feed"} · #${active.id}` : "Configure below & press Start"}
          </span>
        </div>
      </div>

      {/* 2. CUSTOMIZABLE SESSION PARAMETERS BAR */}
      <div className="abs-config-bar">
        <div className="abs-config-grid">
          <label className="abs-field">
            <span className="ov-label-sm">EXECUTION MODE</span>
            <select
              className="mdt-select"
              value={executionMode}
              onChange={(e) => setExecutionMode(e.target.value as "REPLAY_DEMO" | "LIVE_MT5")}
              disabled={Boolean(active)}
            >
              <option value="REPLAY_DEMO">Real MT5 Replay Demo (Watch AI Trade Live Now)</option>
              <option value="LIVE_MT5">Live MT5 Real-Time Feed (Strict S3-E)</option>
            </select>
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">RISK PROFILE</span>
            <select
              className="mdt-select"
              value={riskProfile}
              onChange={(e) => handleProfilePreset(e.target.value as "Conservative" | "Balanced" | "Aggressive" | "Custom")}
              disabled={Boolean(active)}
            >
              <option value="Conservative">Conservative (0.5% / 2% max)</option>
              <option value="Balanced">Balanced (1.0% / 3% max)</option>
              <option value="Aggressive">Aggressive (1.5% / 5% max)</option>
              <option value="Custom">Custom Parameters</option>
            </select>
          </label>

          <label className="abs-field">
            <span className="ov-label-sm">BUDGET (USD)</span>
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
            <span className="ov-label-sm">SESSION TIME (MIN)</span>
            <input
              type="number"
              min={1}
              max={1440}
              className="mdt-input"
              value={durationMin}
              onChange={(e) => setDurationMin(Math.max(1, Math.min(1440, Number(e.target.value) || 30)))}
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
            <span className="ov-label-sm">MAX LOSS (%)</span>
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
              onClick={() => void handleStartBot()}
              disabled={busy || loading}
            >
              <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">smart_toy</span>
              <span>{busy ? "Launching AI..." : "Start AI Bot Session"}</span>
            </button>
          ) : (
            <>
              <button type="button" className="ov-sma-btn active" onClick={() => void handleStepNow()} disabled={busy}>
                <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">skip_next</span>
                <span>Next AI Step</span>
              </button>
              <button type="button" className="aq-btn-neutral" onClick={() => void handleStopBot(false)} disabled={busy}>
                Stop Bot
              </button>
              <button type="button" className="aq-btn-danger-outline" onClick={() => void handleStopBot(true)} disabled={busy}>
                Emergency Stop
              </button>
            </>
          )}
        </div>
      </div>

      {error && <p className="ov-empty-msg ov-text-negative" role="status">{error}</p>}

      {/* 3. SHARED-SCREEN LIVE VISUAL AI VIEWPORT WITH ANIMATED AI CURSOR */}
      <div className="abs-viewport" aria-label="Shared-screen AI bot live viewport">
        <div className="abs-viewport-topbar">
          <div className="ov-title-row">
            <span className="abs-mac-dots" aria-hidden="true"><i /><i /><i /></span>
            <span className="ov-mono-xs ov-text-gold">AURELIA AI LIVE SCREEN SHARE · XAUUSD AUTONOMOUS VIEWPORT</span>
          </div>
          <span className={`bsi-state-pill ${active ? "is-running" : "is-idle"}`}>
            <span className={`ov-dot ${active ? "ov-bg-positive" : "ov-bg-secondary"}`} />
            {active ? `AI CURSOR ACTIVE · ${sc?.action ?? "SCANNING"}` : "STANDBY · PRESS START TO WATCH AI CURSOR"}
          </span>
        </div>

        <div className="abs-stage-grid">
          {/* ZONE 1: Live MT5 Candlestick Chart with AI Entry/SL/TP Overlays */}
          <div className={`abs-zone abs-chart-zone ${cursor.zone === "CHART" ? "is-focused" : ""}`}>
            <div className="abs-zone-head">
              <span className="ov-label-sm">LIVE XAUUSD PRICE ACTION ({active?.mode === "REPLAY_DEMO" ? "MT5 REAL REPLAY" : "MT5 LIVE"})</span>
              <span className="ov-mono-xs ov-text-gold">
                Mark: {state?.portfolio.mark_bid ? `$${state.portfolio.mark_bid.toFixed(2)}` : "—"}
              </span>
            </div>

            {chartSvg ? (
              <svg viewBox={`0 0 ${chartSvg.W} ${chartSvg.H}`} className="abs-svg-chart" role="img" aria-label="AI Bot live candlestick chart">
                {/* Donchian Breakout Level */}
                {sc?.don_high && (
                  <g>
                    <line x1="6" x2={chartSvg.plotW} y1={chartSvg.y(sc.don_high)} y2={chartSvg.y(sc.don_high)} stroke="#D6B15E" strokeDasharray="4 4" strokeWidth="1.2" />
                    <text x={chartSvg.plotW + 4} y={chartSvg.y(sc.don_high) + 4} fill="#D6B15E" fontSize="10" fontFamily="IBM Plex Mono, monospace">
                      BRK {sc.don_high.toFixed(1)}
                    </text>
                  </g>
                )}

                {/* Open Position Entry, Trailing SL & Take Profit lines */}
                {openPos && (
                  <>
                    <line x1="6" x2={chartSvg.plotW} y1={chartSvg.y(openPos.entry_price)} y2={chartSvg.y(openPos.entry_price)} stroke="#3FB984" strokeWidth="1.4" />
                    <text x={chartSvg.plotW + 4} y={chartSvg.y(openPos.entry_price) + 4} fill="#3FB984" fontSize="10" fontFamily="IBM Plex Mono, monospace">
                      BUY {openPos.entry_price.toFixed(1)}
                    </text>

                    <line x1="6" x2={chartSvg.plotW} y1={chartSvg.y(openPos.trailing_stop)} y2={chartSvg.y(openPos.trailing_stop)} stroke="#F08A8A" strokeDasharray="3 3" strokeWidth="1.4" />
                    <text x={chartSvg.plotW + 4} y={chartSvg.y(openPos.trailing_stop) + 4} fill="#F08A8A" fontSize="10" fontFamily="IBM Plex Mono, monospace">
                      SL {openPos.trailing_stop.toFixed(1)}
                    </text>
                  </>
                )}

                {/* Candlesticks */}
                {candles.map((c, idx) => {
                  const cx = 10 + chartSvg.slot * (idx + 0.5);
                  const up = c.close >= c.open;
                  const col = up ? "#3FB984" : "#D86C6C";
                  const top = Math.min(chartSvg.y(c.open), chartSvg.y(c.close));
                  const bh = Math.max(1.5, Math.abs(chartSvg.y(c.open) - chartSvg.y(c.close)));
                  return (
                    <g key={c.id}>
                      <line x1={cx} x2={cx} y1={chartSvg.y(c.high)} y2={chartSvg.y(c.low)} stroke={col} strokeWidth="1.2" />
                      <rect x={cx - chartSvg.bw / 2} y={top} width={chartSvg.bw} height={bh} rx="1" fill={col} />
                    </g>
                  );
                })}
              </svg>
            ) : (
              <p className="ov-empty-msg">Loading real MT5 candles...</p>
            )}
          </div>

          {/* RIGHT SIDE: Zone 2 (AI Brain) + Zone 3 (Autonomous Action Pad) + Zone 4 (Live Position) */}
          <div className="abs-right-stack">
            {/* ZONE 2: AI Brain & Thought Bubble */}
            <div className={`abs-zone ${cursor.zone === "AI_BRAIN" ? "is-focused" : ""}`}>
              <div className="abs-zone-head">
                <span className="ov-label-sm">AI DECISION BRAIN (S3-E META-LABELER)</span>
                <span className="ov-mono-xs ov-text-positive">
                  P(win): {sc?.ai_prob != null ? `${(sc.ai_prob * 100).toFixed(1)}%` : "—"}
                </span>
              </div>
              <p className="abs-thought-bubble">
                “{sc?.detail ?? "Waiting for session start to scan XAUUSD structure..."}”
              </p>
              <div className="abs-mini-metrics">
                <span>EMA20: <strong>{sc?.ema20 ? `$${sc.ema20.toFixed(1)}` : "—"}</strong></span>
                <span>RSI14: <strong>{sc?.rsi14 ? sc.rsi14.toFixed(1) : "—"}</strong></span>
                <span>ATR14: <strong>{sc?.atr14 ? `$${sc.atr14.toFixed(2)}` : "—"}</strong></span>
              </div>
            </div>

            {/* ZONE 3: Autonomous Execution Pad (Buttons the AI Cursor clicks!) */}
            <div className="abs-zone">
              <div className="abs-zone-head">
                <span className="ov-label-sm">AUTONOMOUS AI EXECUTION PAD</span>
                <span className="ov-mono-xs ov-text-secondary">AI-CONTROLLED</span>
              </div>
              <div className="abs-pad-grid">
                <div className={`abs-pad-btn is-buy ${cursor.zone === "BTN_BUY" ? "is-ai-clicked" : ""}`}>
                  <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">trending_up</span>
                  <span>AUTO BUY</span>
                </div>
                <div className={`abs-pad-btn is-hold ${cursor.zone === "BTN_HOLD" ? "is-ai-clicked" : ""}`}>
                  <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">pause_circle</span>
                  <span>HOLD / WAIT</span>
                </div>
                <div className={`abs-pad-btn is-trail ${cursor.zone === "BTN_TRAIL" ? "is-ai-clicked" : ""}`}>
                  <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">shield</span>
                  <span>TRAIL SL</span>
                </div>
                <div className={`abs-pad-btn is-close ${cursor.zone === "BTN_CLOSE" ? "is-ai-clicked" : ""}`}>
                  <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">check_circle</span>
                  <span>AUTO CLOSE</span>
                </div>
              </div>
            </div>

            {/* ZONE 4: Live Active Position Monitor */}
            <div className={`abs-zone ${cursor.zone === "POSITION" ? "is-focused" : ""}`}>
              <div className="abs-zone-head">
                <span className="ov-label-sm">LIVE AI POSITION &amp; RISK MONITOR</span>
                <span className="ov-mono-xs ov-text-gold">{openPos ? "OPEN POSITION" : "FLAT · CASH"}</span>
              </div>
              {openPos ? (
                <div className="abs-pos-live">
                  <div>
                    <strong className="ov-text-positive">BUY {openPos.lots.toFixed(2)} lots</strong>
                    <span className="ov-mono-xs ov-text-secondary">
                      {" "}@ ${openPos.entry_price.toFixed(2)} · SL ${openPos.trailing_stop.toFixed(2)}
                    </span>
                  </div>
                  <strong className={`ov-mono-md ${(openPos.unrealized_pnl_usd ?? 0) >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
                    {(openPos.unrealized_pnl_usd ?? 0) >= 0 ? "+" : ""}${(openPos.unrealized_pnl_usd ?? 0).toFixed(2)} (
                    {(openPos.unrealized_r ?? 0) >= 0 ? "+" : ""}{(openPos.unrealized_r ?? 0).toFixed(2)}R)
                  </strong>
                </div>
              ) : (
                <p className="ov-mono-xs ov-text-secondary" style={{ margin: 0 }}>
                  Standing in 100% CASH — waiting for next qualified breakout setup.
                </p>
              )}
            </div>
          </div>
        </div>

        {/* THE ANIMATED GLOWING AURELIA AI CURSOR OVERLAY */}
        <div
          className={`abs-ai-cursor ${cursor.clicking ? "is-clicking" : ""}`}
          style={{ left: `${cursor.xPct}%`, top: `${cursor.yPct}%` }}
          aria-hidden="true"
        >
          <span className="abs-cursor-ripple" />
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" className="abs-cursor-svg">
            <path
              d="M4 2L19 11.5L11.5 13.5L8.5 21L4 2Z"
              fill="#F0C75E"
              stroke="#0B1017"
              strokeWidth="1.6"
              strokeLinejoin="round"
            />
          </svg>
          <span className="abs-cursor-tag">{cursor.label}</span>
        </div>
      </div>

      {/* 4. OPTIONAL COMPACT DRAWER: CLOSED TRADES JOURNAL OR RAW DEVTOOLS TRACE */}
      <div className="abs-drawer-tabs">
        <button
          type="button"
          className={`bsi-filter-btn ${drawerTab === "journal" ? "active" : ""}`}
          onClick={() => setDrawerTab(drawerTab === "journal" ? "none" : "journal")}
        >
          Closed AI Trades ({state?.portfolio.closed_trades.length ?? 0})
        </button>
        <button
          type="button"
          className={`bsi-filter-btn ${drawerTab === "devtools" ? "active" : ""}`}
          onClick={() => setDrawerTab(drawerTab === "devtools" ? "none" : "devtools")}
        >
          DevTools Trace Log ({state?.traces.length ?? 0})
        </button>
        <span className="ov-mono-xs ov-text-secondary" style={{ marginLeft: "auto" }}>
          Demo/Simulation Scope Only (Baseline v1.1) · End Policy: Auto Close All
        </span>
      </div>

      {drawerTab === "journal" && state && state.portfolio.closed_trades.length > 0 && (
        <div className="mdt-table-wrap">
          <table className="mdt-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Side</th>
                <th>Entry</th>
                <th>Exit</th>
                <th>Lots</th>
                <th>Exit Reason</th>
                <th>Net R</th>
                <th>Net USD</th>
              </tr>
            </thead>
            <tbody>
              {state.portfolio.closed_trades.slice(0, 10).map((t) => (
                <tr key={t.id}>
                  <td>#{t.id}</td>
                  <td>{t.side}</td>
                  <td>${t.entry_price.toFixed(2)}</td>
                  <td>{t.exit_price ? `$${t.exit_price.toFixed(2)}` : "—"}</td>
                  <td>{t.lots.toFixed(2)}</td>
                  <td>{t.exit_reason ?? "—"}</td>
                  <td className={(t.realized_r ?? 0) >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                    {(t.realized_r ?? 0) >= 0 ? "+" : ""}{(t.realized_r ?? 0).toFixed(2)}R
                  </td>
                  <td className={(t.realized_pnl_usd ?? 0) >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                    {(t.realized_pnl_usd ?? 0) >= 0 ? "+" : ""}${(t.realized_pnl_usd ?? 0).toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {drawerTab === "devtools" && state && (
        <div className="bsi-trace-list">
          {state.traces.slice(0, 15).map((tr) => (
            <div key={tr.id} className="bsi-trace-row">
              <span className="bsi-trace-time">{tr.timestamp ? tr.timestamp.slice(11, 19) + "Z" : "—"}</span>
              <span className={`bsi-trace-tag tag-${tr.decision.toLowerCase()}`}>{tr.decision}</span>
              <span className="bsi-trace-stage">{tr.stage}</span>
              <span className="bsi-trace-summary">{tr.summary}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
