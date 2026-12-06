import { useCallback, useEffect, useState } from "react";
import PaperTradingPanel from "./PaperTradingPanel";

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
  balance: number;
  equity: number;
  open_positions: MT5Position[];
  reported_at: string | null;
  is_fresh: boolean;
  source: string;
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

type LiveState = {
  mt5_account: MT5Account | null;
  active_session: { id: number; state: string } | null;
  traces: BotTrace[];
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

export default function PositionsLogsPage({ authenticatedFetch }: Props) {
  const [state, setState] = useState<LiveState | null>(null);
  const [stageFilter, setStageFilter] = useState("ALL");
  const [selectedTraceId, setSelectedTraceId] = useState<number | null>(null);
  const [resetBusy, setResetBusy] = useState(false);
  const [resetMsg, setResetMsg] = useState("");
  const [error, setError] = useState("");

  const loadState = useCallback(async () => {
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/live-state");
      if (!resp.ok) throw new Error(`Unable to load positions & traces (HTTP ${resp.status}).`);
      const json = (await resp.json()) as LiveState;
      setState(json);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Positions & logs unavailable.");
    }
  }, [authenticatedFetch]);

  useEffect(() => {
    void loadState();
    const id = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void loadState();
    }, 5000);
    return () => window.clearInterval(id);
  }, [loadState]);

  async function handleResetPaperLedger() {
    setResetBusy(true);
    setResetMsg("");
    setError("");
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/paper-ledger", { method: "DELETE" });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Reset failed (HTTP ${resp.status}).`);
      }
      const json = (await resp.json()) as LiveState;
      setState(json);
      setResetMsg("Cleared simulated paper-trade records and old trace logs.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset ledger.");
    } finally {
      setResetBusy(false);
    }
  }

  const acct = state?.mt5_account ?? null;
  const traces = state?.traces ?? [];
  const filteredTraces = stageFilter === "ALL" ? traces : traces.filter((t) => t.stage === stageFilter);
  const inspected =
    (selectedTraceId !== null ? filteredTraces.find((t) => t.id === selectedTraceId) : null) ??
    filteredTraces[0] ??
    null;

  return (
    <div className="ov-page-stack">
      {/* 1. REAL MT5 BROKER OPEN POSITIONS (SOURCE OF TRUTH) */}
      <section className="ov-panel s3e-panel" aria-label="Real MT5 Broker Positions">
        <header className="ov-panel-header">
          <div className="ov-title-row">
            <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
              verified_user
            </span>
            <h2 className="ov-panel-title">MT5 Broker Open Positions (Source of Truth)</h2>
            <span className="ov-pair-chip">
              {acct ? `${acct.server} · ${acct.trade_mode}` : "BRIDGE OFFLINE"}
            </span>
          </div>
          <span className="ov-mono-xs ov-text-secondary">
            {acct?.reported_at ? `Reported ${acct.reported_at.slice(0, 19).replace("T", " ")} UTC` : "No MT5 snapshot"}
          </span>
        </header>

        {error && <p className="ov-empty-msg ov-text-negative" role="status">{error}</p>}

        {!acct ? (
          <p className="ov-empty-msg">
            MT5 broker positions unavailable — start `tools/mt5_bridge/mt5_auto_bridge.py` connected to MetaTrader 5.
          </p>
        ) : acct.open_positions.length === 0 ? (
          <p className="ov-empty-msg">
            0 open positions reported by MetaTrader 5 ({acct.server} · Login #{acct.login} · Balance {acct.currency} {acct.balance.toLocaleString("en-US", { minimumFractionDigits: 2 })}).
          </p>
        ) : (
          <div className="mdt-table-wrap">
            <table className="mdt-table">
              <thead>
                <tr>
                  <th>Ticket</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th>Volume</th>
                  <th>Open</th>
                  <th>Current</th>
                  <th>SL</th>
                  <th>TP</th>
                  <th>Swap</th>
                  <th>Profit</th>
                </tr>
              </thead>
              <tbody>
                {acct.open_positions.map((p) => (
                  <tr key={p.ticket}>
                    <td>#{p.ticket}</td>
                    <td>{p.symbol}</td>
                    <td className={p.side === "BUY" ? "ov-text-positive" : "ov-text-negative"}>{p.side}</td>
                    <td>{p.volume}</td>
                    <td>{p.price_open}</td>
                    <td>{p.price_current}</td>
                    <td>{p.sl}</td>
                    <td>{p.tp}</td>
                    <td>{p.swap}</td>
                    <td className={Number(p.profit) >= 0 ? "ov-text-positive" : "ov-text-negative"}>{p.profit}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 2. PAPER-TRADING LEDGER + RESET CONTROL */}
      <PaperTradingPanel authenticatedFetch={authenticatedFetch} />

      {/* 3. APPEND-ONLY EXECUTION TRACE AUDIT LOG */}
      <section className="ov-panel bsi-root" aria-label="Execution Audit Traces">
        <header className="ov-panel-header bsi-header">
          <div className="ov-title-row">
            <span className="material-symbols-outlined ov-icon-20 ov-text-secondary" aria-hidden="true">
              receipt_long
            </span>
            <h2 className="ov-panel-title">Session Evaluation &amp; Execution Audit Log</h2>
            <span className="ov-badge-muted">{traces.length} RECORDS</span>
          </div>

          <div className="bsi-controls">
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
            <button
              type="button"
              className="aq-btn-danger-outline"
              onClick={() => void handleResetPaperLedger()}
              disabled={resetBusy || Boolean(state?.active_session)}
              title="Clear simulated paper trades & old trace rows (requires no active session)"
            >
              {resetBusy ? "Clearing..." : "Reset Paper Ledger"}
            </button>
          </div>
        </header>

        {resetMsg && <p className="ov-mono-xs ov-text-positive">{resetMsg}</p>}

        <div className="bsi-devtools-grid">
          <div className="bsi-stream-pane">
            <div className="bsi-trace-list">
              {filteredTraces.length === 0 ? (
                <p className="ov-empty-msg">No session traces recorded yet.</p>
              ) : (
                filteredTraces.map((tr) => (
                  <button
                    key={tr.id}
                    type="button"
                    className={`bsi-trace-row ${inspected?.id === tr.id ? "is-selected" : ""}`}
                    onClick={() => setSelectedTraceId(tr.id)}
                  >
                    <span className="bsi-trace-time">
                      {tr.timestamp ? tr.timestamp.slice(11, 19) + "Z" : "—"}
                    </span>
                    <span className={`bsi-trace-tag tag-${tr.decision.toLowerCase()}`}>{tr.decision}</span>
                    <span className="bsi-trace-stage">{tr.stage}</span>
                    <span className="bsi-trace-summary">{tr.summary}</span>
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="bsi-inspect-pane">
            <div className="bsi-pane-bar">
              <span className="ov-label-sm">AUDIT RECORD PAYLOAD {inspected ? `(#${inspected.id})` : ""}</span>
            </div>
            {inspected ? (
              <pre className="bsi-json-view">{JSON.stringify(inspected, null, 2)}</pre>
            ) : (
              <p className="ov-empty-msg">Select a trace record to inspect its exact source payload.</p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
