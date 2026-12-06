import { useCallback, useEffect, useState } from "react";
import { playAnalysisChime, playLevelPlotPing, playUiClick, readSoundEnabled } from "./soundEffects";

type PipelineStage = {
  step: number;
  id: string;
  label: string;
  status: string;
  value: string;
};

type TradingSession = {
  id: number;
  strategy_id: string;
  instrument: string;
  mode: string;
  risk_profile: string;
  budget_usd: number;
  risk_per_trade_pct: number;
  max_session_loss_pct: number;
  end_policy: string;
  state: string;
  kill_flag: boolean;
  scheduled_start: string | null;
  scheduled_end: string | null;
  started_at: string | null;
  ended_at: string | null;
  end_reason: string | null;
  remaining_seconds: number;
};

type BotTrace = {
  id: number;
  session_id: number | null;
  timestamp: string | null;
  stage: string;
  decision: string;
  summary: string;
  payload: Record<string, unknown>;
};

type InspectorState = {
  active_session: TradingSession | null;
  latest_session: TradingSession | null;
  pipeline_stages: PipelineStage[];
  traces: BotTrace[];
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

function fmtShortTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().slice(11, 19) + "Z";
}

export default function BotSessionInspector({ authenticatedFetch }: Props) {
  const [state, setState] = useState<InspectorState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [riskProfile, setRiskProfile] = useState<"Conservative" | "Balanced" | "Aggressive">("Balanced");
  const [budgetUsd, setBudgetUsd] = useState(10000);
  const [durationMin, setDurationMin] = useState(60);
  const [stageFilter, setStageFilter] = useState("ALL");
  const [selectedTraceId, setSelectedTraceId] = useState<number | null>(null);
  const [autoFollow, setAutoFollow] = useState(true);

  const loadState = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setError("");
      try {
        const resp = await authenticatedFetch("/api/v1/sessions/live-state");
        if (!resp.ok) throw new Error(`Session inspector unavailable (HTTP ${resp.status}).`);
        const json = (await resp.json()) as InspectorState;
        setState(json);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to load session inspector.");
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
    }, 4000);
    return () => window.clearInterval(id);
  }, [loadState]);

  async function handleStartSession() {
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
          consent_acknowledged: true,
        }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Unable to start session (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as InspectorState;
      setState(json);
      setAutoFollow(true);
      playAnalysisChime(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start autonomous session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStopSession(emergency: boolean) {
    if (!state?.active_session) return;
    setBusy(true);
    setError("");
    try {
      const url = emergency
        ? `/api/v1/sessions/${state.active_session.id}/emergency-stop`
        : `/api/v1/sessions/${state.active_session.id}/stop`;
      const resp = await authenticatedFetch(url, { method: "POST" });
      if (!resp.ok) throw new Error(`Stop failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as InspectorState;
      setState(json);
      playLevelPlotPing(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleManualTick() {
    setBusy(true);
    setError("");
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/tick", { method: "POST" });
      if (!resp.ok) throw new Error(`Tick failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as { state: InspectorState };
      setState(json.state);
      playUiClick(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Tick failed.");
    } finally {
      setBusy(false);
    }
  }

  const active = state?.active_session ?? null;
  const traces = state?.traces ?? [];
  const filteredTraces =
    stageFilter === "ALL" ? traces : traces.filter((t) => t.stage === stageFilter);

  const inspectedTrace =
    (!autoFollow && selectedTraceId !== null
      ? filteredTraces.find((t) => t.id === selectedTraceId)
      : null) ??
    filteredTraces[0] ??
    null;

  return (
    <section className="ov-panel bsi-root" aria-label="AI Bot Autonomous Session & Live Execution Inspector">
      {/* Header + Autonomous Session Controls */}
      <header className="ov-panel-header bsi-header">
        <div className="ov-title-row">
          <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
            terminal
          </span>
          <h2 className="ov-panel-title">AI Bot Autonomous Session &amp; Live Execution Inspector</h2>
          <span className={`bsi-state-pill ${active ? "is-running" : "is-idle"}`}>
            <span className={`ov-dot ${active ? "ov-bg-positive" : "ov-bg-secondary"}`} />
            {active
              ? `RUNNING #${active.id} · ${fmtCountdown(active.remaining_seconds)}`
              : "IDLE · DEMO/SIMULATION ONLY"}
          </span>
        </div>

        <div className="bsi-controls">
          {!active ? (
            <>
              <select
                aria-label="Risk profile"
                className="mdt-select"
                value={riskProfile}
                onChange={(e) => setRiskProfile(e.target.value as "Conservative" | "Balanced" | "Aggressive")}
              >
                <option value="Conservative">Conservative (0.5% / 2% max)</option>
                <option value="Balanced">Balanced (1.0% / 3% max)</option>
                <option value="Aggressive">Aggressive (1.5% / 5% max)</option>
              </select>

              <input
                type="number"
                aria-label="Session budget USD"
                className="mdt-input bsi-num"
                min={500}
                step={500}
                value={budgetUsd}
                onChange={(e) => setBudgetUsd(Math.max(500, Number(e.target.value) || 10000))}
              />

              <select
                aria-label="Session duration"
                className="mdt-select"
                value={durationMin}
                onChange={(e) => setDurationMin(Number(e.target.value))}
              >
                <option value={15}>15 min</option>
                <option value={60}>1 hour</option>
                <option value={240}>4 hours</option>
                <option value={480}>8 hours</option>
              </select>

              <button
                type="button"
                className="mdt-analyze-btn"
                onClick={() => void handleStartSession()}
                disabled={busy || loading}
              >
                <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">play_circle</span>
                <span>{busy ? "Starting..." : "Start Auto Session"}</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="ov-sma-btn active"
                onClick={() => void handleManualTick()}
                disabled={busy}
              >
                <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">bolt</span>
                <span>Tick Now</span>
              </button>
              <button
                type="button"
                className="aq-btn-neutral"
                onClick={() => void handleStopSession(false)}
                disabled={busy}
              >
                Stop Bot
              </button>
              <button
                type="button"
                className="aq-btn-danger-outline"
                onClick={() => void handleStopSession(true)}
                disabled={busy}
              >
                Emergency Stop
              </button>
            </>
          )}
        </div>
      </header>

      {error && <p className="ov-empty-msg ov-text-negative" role="status">{error}</p>}

      {/* 6-Stage Real-Time Pipeline Visualizer (Baseline v1.1 Logical Chain) */}
      {state && (
        <div className="bsi-pipeline" aria-label="6-stage bot decision pipeline">
          {state.pipeline_stages.map((st) => (
            <div
              key={st.id}
              className={`bsi-stage-card ${
                st.status === "PASS"
                  ? "is-pass"
                  : st.status === "BLOCK"
                    ? "is-block"
                    : "is-wait"
              }`}
            >
              <div className="bsi-stage-top">
                <span className="bsi-stage-num">0{st.step}</span>
                <span className="bsi-stage-badge">{st.status}</span>
              </div>
              <strong className="bsi-stage-label">{st.label}</strong>
              <span className="ov-mono-xs ov-text-secondary">{st.value}</span>
            </div>
          ))}
        </div>
      )}

      {/* Split-Screen Shared-Screen / DevTools Live Inspector */}
      <div className="bsi-devtools-grid">
        {/* Left Pane: Live Execution Stream */}
        <div className="bsi-stream-pane">
          <div className="bsi-pane-bar">
            <div className="ov-title-row">
              <span className="ov-dot ov-bg-positive" />
              <span className="ov-label-sm">LIVE AI EXECUTION STREAM (AUTO 4S)</span>
            </div>
            <div className="bsi-filter-pills">
              {["ALL", "SESSION_LIFECYCLE", "MARKET_SCAN", "EXECUTION", "RISK_ENGINE"].map((f) => (
                <button
                  key={f}
                  type="button"
                  className={`bsi-filter-btn ${stageFilter === f ? "active" : ""}`}
                  onClick={() => setStageFilter(f)}
                >
                  {f === "ALL" ? "All" : f.replace("_", " ")}
                </button>
              ))}
            </div>
          </div>

          <div className="bsi-trace-list" role="log" aria-live="polite">
            {filteredTraces.length === 0 ? (
              <p className="ov-empty-msg">
                No execution traces yet. Click <strong>Start Auto Session</strong> to watch the AI bot evaluate MT5 candles in real time.
              </p>
            ) : (
              filteredTraces.map((tr) => {
                const isSelected = inspectedTrace?.id === tr.id;
                return (
                  <button
                    key={tr.id}
                    type="button"
                    className={`bsi-trace-row ${isSelected ? "is-selected" : ""}`}
                    onClick={() => {
                      setSelectedTraceId(tr.id);
                      setAutoFollow(false);
                      playUiClick(readSoundEnabled());
                    }}
                  >
                    <span className="bsi-trace-time">{fmtShortTime(tr.timestamp)}</span>
                    <span className={`bsi-trace-tag tag-${tr.decision.toLowerCase()}`}>{tr.decision}</span>
                    <span className="bsi-trace-stage">{tr.stage}</span>
                    <span className="bsi-trace-summary">{tr.summary}</span>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Pane: DevTools / Inspect-Element JSON Payload Inspector */}
        <div className="bsi-inspect-pane">
          <div className="bsi-pane-bar">
            <span className="ov-label-sm">
              INSPECT ELEMENT · DECISION PAYLOAD {inspectedTrace ? `(#${inspectedTrace.id})` : ""}
            </span>
            <button
              type="button"
              className={`bsi-filter-btn ${autoFollow ? "active" : ""}`}
              onClick={() => setAutoFollow((v) => !v)}
            >
              {autoFollow ? "Auto-Follow: ON" : "Pinned"}
            </button>
          </div>

          {inspectedTrace ? (
            <pre className="bsi-json-view">
              {JSON.stringify(
                {
                  trace_id: inspectedTrace.id,
                  session_id: inspectedTrace.session_id,
                  timestamp_utc: inspectedTrace.timestamp,
                  stage: inspectedTrace.stage,
                  decision: inspectedTrace.decision,
                  summary: inspectedTrace.summary,
                  ...inspectedTrace.payload,
                },
                null,
                2,
              )}
            </pre>
          ) : (
            <p className="ov-empty-msg">Select a trace row on the left to inspect its exact inputs and decision math.</p>
          )}
        </div>
      </div>

      <p className="ov-mono-xs ov-text-secondary bsi-disclaimer">
        Architecture Baseline v1.1 · Demo/Simulation Scope Only · A session may end in profit, loss, or no trades · Calculated exposure is estimated risk, never a maximum-loss guarantee.
      </p>
    </section>
  );
}
