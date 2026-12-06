import { useCallback, useEffect, useState } from "react";
import { playAnalysisChime, playLevelPlotPing, readSoundEnabled } from "./soundEffects";

type PaperTrade = {
  id: number;
  strategy_id: string;
  instrument: string;
  side: string;
  status: "OPEN" | "CLOSED";
  entry_price: number;
  stop_loss: number;
  trailing_stop: number;
  initial_risk_pts: number;
  lots: number;
  risk_usd: number;
  ai_win_prob: number | null;
  entry_time: string | null;
  exit_price: number | null;
  exit_time: string | null;
  exit_reason: string | null;
  realized_pnl_usd: number | null;
  realized_r: number | null;
  unrealized_pnl_usd: number | null;
  unrealized_r: number | null;
  notes: string | null;
};

type PaperPortfolio = {
  execution_mode: string;
  starting_capital_usd: number;
  risk_pct: number;
  equity_usd: number;
  realized_pnl_usd: number;
  unrealized_pnl_usd: number;
  realized_r_total: number;
  closed_trades_count: number;
  win_rate_pct: number;
  profit_factor: number | null;
  mark_bid: number | null;
  mark_ask: number | null;
  quote_timestamp: string | null;
  s3e_signal: string;
  s3e_reason: string;
  s3e_ai_prob: number | null;
  open_positions: PaperTrade[];
  closed_trades: PaperTrade[];
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

export default function PaperTradingPanel({ authenticatedFetch }: Props) {
  const [portfolio, setPortfolio] = useState<PaperPortfolio | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [error, setError] = useState("");
  const [autoMonitor, setAutoMonitor] = useState(true);

  const fetchPortfolio = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setError("");
      try {
        const resp = await authenticatedFetch("/api/v1/strategies/paper/portfolio");
        if (!resp.ok) throw new Error(`Paper portfolio unavailable (HTTP ${resp.status}).`);
        const json = (await resp.json()) as PaperPortfolio;
        setPortfolio(json);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to load paper portfolio.");
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [authenticatedFetch],
  );

  useEffect(() => {
    void fetchPortfolio(false);
  }, [fetchPortfolio]);

  useEffect(() => {
    if (!autoMonitor) return;
    const id = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void fetchPortfolio(true);
      }
    }, 5000);
    return () => window.clearInterval(id);
  }, [autoMonitor, fetchPortfolio]);

  async function runAction(endpoint: string, chime: "analysis" | "plot") {
    setBusy(true);
    setError("");
    try {
      const resp = await authenticatedFetch(endpoint, { method: "POST" });
      if (!resp.ok) throw new Error(`Action failed (HTTP ${resp.status}).`);
      const json = (await resp.json()) as { action: string; detail: string; portfolio: PaperPortfolio };
      setPortfolio(json.portfolio);
      setStatusMsg(`${json.action}: ${json.detail}`);
      if (chime === "analysis") playAnalysisChime(readSoundEnabled());
      else playLevelPlotPing(readSoundEnabled());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Paper action failed.");
    } finally {
      setBusy(false);
    }
  }

  const openPos = portfolio?.open_positions[0] ?? null;

  return (
    <section className="ov-panel s3e-panel" aria-label="Live MT5 S3-E Paper Trading Engine">
      <header className="ov-panel-header">
        <div className="ov-title-row">
          <span className="material-symbols-outlined ov-icon-20 ov-text-positive" aria-hidden="true">
            monitoring
          </span>
          <h2 className="ov-panel-title">Live MT5 Paper-Trading Engine · S3-E</h2>
          <span className="ov-pair-chip">POSTGRES LEDGER · NO LIVE ORDERS</span>
        </div>

        <div className="mdt-analysis-actions">
          <button
            type="button"
            className={`aq-toggle-pill ${autoMonitor ? "is-on" : ""}`}
            onClick={() => setAutoMonitor((v) => !v)}
          >
            <span>AUTO 5S {autoMonitor ? "ON" : "OFF"}</span>
            <span className="aq-toggle-knob" />
          </button>
          <button
            type="button"
            className="mdt-analyze-btn"
            onClick={() => void runAction("/api/v1/strategies/paper/step", "analysis")}
            disabled={busy || loading}
          >
            <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">play_arrow</span>
            <span>{busy ? "Running..." : "Evaluate & Step S3-E"}</span>
          </button>
        </div>
      </header>

      {error && <p className="ov-empty-msg ov-text-negative" role="status">{error}</p>}
      {statusMsg && <p className="ov-mono-xs ov-text-gold" role="status">{statusMsg}</p>}

      {portfolio && (
        <>
          {/* KPI Summary Strip */}
          <div className="s3e-live-grid">
            <div className="s3e-card">
              <span className="ov-label-sm">PAPER EQUITY</span>
              <strong className="s3e-big ov-text-primary">${portfolio.equity_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })}</strong>
              <span className="ov-mono-xs ov-text-secondary">Start: ${portfolio.starting_capital_usd.toLocaleString()}</span>
            </div>
            <div className="s3e-card">
              <span className="ov-label-sm">UNREALIZED P&amp;L</span>
              <strong className={`s3e-big ${portfolio.unrealized_pnl_usd >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
                {portfolio.unrealized_pnl_usd >= 0 ? "+" : ""}${portfolio.unrealized_pnl_usd.toFixed(2)}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                Mark Bid: {portfolio.mark_bid ? `$${portfolio.mark_bid.toFixed(2)}` : "—"}
              </span>
            </div>
            <div className="s3e-card">
              <span className="ov-label-sm">REALIZED P&amp;L</span>
              <strong className={`s3e-big ${portfolio.realized_pnl_usd >= 0 ? "ov-text-positive" : "ov-text-negative"}`}>
                {portfolio.realized_pnl_usd >= 0 ? "+" : ""}${portfolio.realized_pnl_usd.toFixed(2)}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                {portfolio.realized_r_total >= 0 ? "+" : ""}{portfolio.realized_r_total.toFixed(2)}R ({portfolio.closed_trades_count} closed)
              </span>
            </div>
            <div className="s3e-card">
              <span className="ov-label-sm">PAPER WIN RATE / PF</span>
              <strong className="s3e-big ov-text-gold">
                {portfolio.win_rate_pct.toFixed(1)}% · PF {portfolio.profit_factor ?? "—"}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">Signal: {portfolio.s3e_signal}</span>
            </div>
          </div>

          {/* Active Position Box (matching Aurelia mockup style!) */}
          <div className="s3e-box">
            <div className="s3e-box-head">
              <span className="ov-body-medium ov-text-primary">
                Active Paper Position ({portfolio.open_positions.length})
              </span>
              <div className="mdt-analysis-actions">
                {!openPos ? (
                  <button
                    type="button"
                    className="ov-sma-btn active"
                    onClick={() => void runAction("/api/v1/strategies/paper/simulate-open", "plot")}
                    disabled={busy}
                  >
                    + Simulate S3-E Entry (Paper)
                  </button>
                ) : (
                  <button
                    type="button"
                    className="aq-btn-danger-outline"
                    onClick={() => void runAction("/api/v1/strategies/paper/close", "plot")}
                    disabled={busy}
                  >
                    Close Paper Position at Bid
                  </button>
                )}
              </div>
            </div>

            {openPos ? (
              <div className="aq-emerald-hero">
                <div className="aq-emerald-top">
                  <span className="aq-emerald-symbol">
                    {openPos.side} {openPos.instrument} · {openPos.lots.toFixed(2)} lots
                  </span>
                  <span className="ov-mono-xs ov-text-gold">
                    Trail SL: ${openPos.trailing_stop.toFixed(2)} (Init SL: ${openPos.stop_loss.toFixed(2)})
                  </span>
                </div>
                <div className="aq-emerald-price">
                  {(openPos.unrealized_pnl_usd ?? 0) >= 0 ? "+" : ""}${(openPos.unrealized_pnl_usd ?? 0).toFixed(2)}
                  <span className="aq-emerald-sub">
                    {" "}({(openPos.unrealized_r ?? 0) >= 0 ? "+" : ""}{(openPos.unrealized_r ?? 0).toFixed(2)}R · Entry ${openPos.entry_price.toFixed(2)})
                  </span>
                </div>
              </div>
            ) : (
              <p className="ov-empty-msg">
                No open paper position. S3-E is currently: <strong>{portfolio.s3e_signal}</strong> — {portfolio.s3e_reason}
              </p>
            )}
          </div>

          {/* Closed Paper-Trade Ledger Table */}
          {portfolio.closed_trades.length > 0 && (
            <div className="s3e-box">
              <span className="ov-body-medium ov-text-primary">Closed Paper-Trade Journal</span>
              <div className="mdt-table-wrap">
                <table className="mdt-table">
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Entry</th>
                      <th>Exit</th>
                      <th>Lots</th>
                      <th>Reason</th>
                      <th>Net R</th>
                      <th>Net USD</th>
                    </tr>
                  </thead>
                  <tbody>
                    {portfolio.closed_trades.map((t) => (
                      <tr key={t.id}>
                        <td>#{t.id}</td>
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
            </div>
          )}
        </>
      )}
    </section>
  );
}
