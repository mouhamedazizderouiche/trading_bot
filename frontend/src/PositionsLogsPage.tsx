import { useCallback, useEffect, useState } from "react";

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
  bridge_online: boolean;
  login: number;
  server: string;
  trade_mode: string;
  margin_mode: string;
  currency: string;
  balance: number;
  equity: number;
  open_positions: MT5Position[];
  reported_at: string | null;
};

type OrderIntentRow = {
  id: number;
  session_id: number;
  kind: string;
  status: string;
  mt5_order_ticket: number | null;
  mt5_position_id: number | null;
  mt5_retcode: number | null;
  snapshot: Record<string, unknown>;
  raw_response: Record<string, unknown> | null;
  created_at: string;
};

type BrokerDealRow = {
  id: number;
  session_id: number | null;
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

type SessionSummaryRow = {
  id: number;
  state: string;
  budget_amount: number;
  budget_currency: string;
  magic_number: number;
  scheduled_start_at: string;
  scheduled_end_at: string;
  end_reason: string | null;
};

type LiveState = {
  mt5_account: MT5Account | null;
  recent_intents: OrderIntentRow[];
  recent_deals: BrokerDealRow[];
  recent_sessions: SessionSummaryRow[];
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

function fmtUtc(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return `${iso.slice(0, 19).replace("T", " ")} UTC`;
  }
  return `${parsed.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

export default function PositionsLogsPage({ authenticatedFetch }: Props) {
  const [state, setState] = useState<LiveState | null>(null);
  const [selectedIntentId, setSelectedIntentId] = useState<number | null>(null);
  const [error, setError] = useState("");

  const loadState = useCallback(async () => {
    try {
      const resp = await authenticatedFetch("/api/v1/sessions/live-state");
      if (!resp.ok) throw new Error(`Unable to load positions & execution logs (HTTP ${resp.status}).`);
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
    }, 3000);
    return () => window.clearInterval(id);
  }, [loadState]);

  const acct = state?.mt5_account ?? null;
  const intents = state?.recent_intents ?? [];
  const deals = state?.recent_deals ?? [];
  const sessions = state?.recent_sessions ?? [];
  const inspectedIntent =
    (selectedIntentId !== null ? intents.find((i) => i.id === selectedIntentId) : null) ??
    intents[0] ??
    null;

  return (
    <div className="ov-page-stack">
      {error && (
        <div className="ov-panel" role="alert" style={{ padding: "12px 16px", borderLeft: "3px solid #e06c75" }}>
          <span className="ov-text-negative">{error}</span>
        </div>
      )}

      {/* 1. REAL MT5 BROKER OPEN POSITIONS (SOURCE OF TRUTH) */}
      <section className="ov-panel s3e-panel" aria-label="Real MT5 Broker Positions">
        <header className="ov-panel-header">
          <div className="ov-title-row">
            <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
              verified_user
            </span>
            <h2 className="ov-panel-title">MT5 Broker Open Positions (Source of Truth)</h2>
            <span className="ov-pair-chip">
              {acct ? `${acct.server} · ${acct.trade_mode} · ${acct.margin_mode.toUpperCase()}` : "BRIDGE OFFLINE"}
            </span>
          </div>
          <span className="ov-mono-xs ov-text-secondary">
            {acct?.reported_at ? `Reported ${fmtUtc(acct.reported_at)}` : "No MT5 snapshot"}
          </span>
        </header>

        {!acct ? (
          <p className="ov-empty-msg">
            MT5 broker positions unavailable — start the MT5 bridge connected to MetaTrader 5.
          </p>
        ) : acct.open_positions.length === 0 ? (
          <p className="ov-empty-msg">
            0 open positions reported by MetaTrader 5 ({acct.server} · Login #{acct.login} · Balance{" "}
            {acct.balance.toLocaleString("en-US", { minimumFractionDigits: 2 })} {acct.currency}).
          </p>
        ) : (
          <div className="mdt-table-wrap">
            <table className="mdt-table">
              <thead>
                <tr>
                  <th>Ticket</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th>Lots</th>
                  <th>Open</th>
                  <th>Current</th>
                  <th>Broker SL</th>
                  <th>Protection</th>
                  <th>TP</th>
                  <th>Swap</th>
                  <th>Live P&amp;L</th>
                </tr>
              </thead>
              <tbody>
                {acct.open_positions.map((p) => {
                  const hasSl = Number(p.sl) > 0;
                  const pnl = Number(p.profit) + Number(p.swap);
                  return (
                    <tr key={p.ticket}>
                      <td>#{p.ticket}</td>
                      <td>{p.symbol}</td>
                      <td className={p.side === "BUY" ? "ov-text-positive" : "ov-text-negative"}>{p.side}</td>
                      <td>{p.volume}</td>
                      <td>{Number(p.price_open).toFixed(2)}</td>
                      <td>{Number(p.price_current).toFixed(2)}</td>
                      <td>{hasSl ? Number(p.sl).toFixed(2) : "NONE"}</td>
                      <td className={hasSl ? "ov-text-positive" : "ov-text-negative"}>
                        {hasSl ? "SL CONFIRMED" : "UNVERIFIED"}
                      </td>
                      <td>{Number(p.tp) > 0 ? Number(p.tp).toFixed(2) : "—"}</td>
                      <td>{Number(p.swap).toFixed(2)}</td>
                      <td className={pnl >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                        {pnl >= 0 ? "+" : ""}
                        {pnl.toFixed(2)} {acct.currency}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 2. CONFIRMED MT5 BROKER DEALS (ACCOUNTING SOURCE OF TRUTH) */}
      <section className="ov-panel s3e-panel" aria-label="Confirmed MT5 Broker Deals">
        <header className="ov-panel-header">
          <div className="ov-title-row">
            <h2 className="ov-panel-title">Confirmed MT5 Broker Deals ({deals.length})</h2>
            <span className="ov-badge-muted">APPEND-ONLY ACCOUNTING TRUTH</span>
          </div>
        </header>

        {deals.length === 0 ? (
          <p className="ov-empty-msg">No MT5 broker deals recorded yet.</p>
        ) : (
          <div className="mdt-table-wrap">
            <table className="mdt-table">
              <thead>
                <tr>
                  <th>Deal #</th>
                  <th>Session</th>
                  <th>Entry</th>
                  <th>Side</th>
                  <th>Lots</th>
                  <th>Price</th>
                  <th>Commission</th>
                  <th>Swap</th>
                  <th>Gross Profit</th>
                  <th>Net P&amp;L</th>
                  <th>Broker Time</th>
                </tr>
              </thead>
              <tbody>
                {deals.map((d) => (
                  <tr key={d.id}>
                    <td>#{d.deal_ticket}</td>
                    <td>{d.session_id ? `#${d.session_id}` : "External"}</td>
                    <td>{d.entry_type}</td>
                    <td className={d.side === "BUY" ? "ov-text-positive" : "ov-text-negative"}>{d.side}</td>
                    <td>{d.volume.toFixed(2)}</td>
                    <td>{d.price.toFixed(2)}</td>
                    <td>{d.commission.toFixed(2)}</td>
                    <td>{d.swap.toFixed(2)}</td>
                    <td>{d.profit.toFixed(2)}</td>
                    <td className={d.net >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                      {d.net >= 0 ? "+" : ""}
                      {d.net.toFixed(2)}
                    </td>
                    <td>{fmtUtc(d.broker_timestamp)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 3. ORDER INTENTS & EXECUTION AUDIT LOG (APPEND-ONLY) */}
      <section className="ov-panel s3e-panel" aria-label="Order Intents Audit Log">
        <header className="ov-panel-header">
          <div className="ov-title-row">
            <h2 className="ov-panel-title">Order Intents &amp; Execution Audit ({intents.length})</h2>
            <span className="ov-badge-muted">IMMUTABLE</span>
          </div>
        </header>

        {intents.length === 0 ? (
          <p className="ov-empty-msg">No order intents recorded yet.</p>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr", gap: "16px" }}>
            <div className="mdt-table-wrap">
              <table className="mdt-table">
                <thead>
                  <tr>
                    <th>Intent</th>
                    <th>Session</th>
                    <th>Kind</th>
                    <th>Status</th>
                    <th>MT5 Ticket</th>
                    <th>Retcode</th>
                    <th>Time</th>
                  </tr>
                </thead>
                <tbody>
                  {intents.map((i) => (
                    <tr
                      key={i.id}
                      onClick={() => setSelectedIntentId(i.id)}
                      style={{
                        cursor: "pointer",
                        background:
                          inspectedIntent?.id === i.id ? "rgba(214, 177, 94, 0.1)" : undefined,
                      }}
                    >
                      <td>#{i.id}</td>
                      <td>#{i.session_id}</td>
                      <td>{i.kind.toUpperCase()}</td>
                      <td
                        className={
                          i.status === "REJECTED" || i.status === "UNKNOWN"
                            ? "ov-text-negative"
                            : i.status === "POSITION_RECONCILED" || i.status === "CLOSED"
                              ? "ov-text-positive"
                              : "ov-text-gold"
                        }
                      >
                        {i.status}
                      </td>
                      <td>{i.mt5_order_ticket ? `#${i.mt5_order_ticket}` : "—"}</td>
                      <td>{i.mt5_retcode ?? "—"}</td>
                      <td>{fmtUtc(i.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="ov-panel" style={{ padding: "12px" }}>
              <span className="ov-label-sm">INTENT #{inspectedIntent?.id ?? "—"} PAYLOAD</span>
              <pre
                style={{
                  marginTop: "8px",
                  fontSize: "11px",
                  overflowX: "auto",
                  color: "#9aa7b6",
                  whiteSpace: "pre-wrap",
                }}
              >
                {inspectedIntent
                  ? JSON.stringify(
                      {
                        snapshot: inspectedIntent.snapshot,
                        raw_response: inspectedIntent.raw_response,
                      },
                      null,
                      2,
                    )
                  : "Select an intent row to inspect."}
              </pre>
            </div>
          </div>
        )}
      </section>

      {/* 4. RECENT AUTONOMOUS SESSIONS */}
      <section className="ov-panel s3e-panel" aria-label="Recent Trading Sessions">
        <header className="ov-panel-header">
          <h2 className="ov-panel-title">Recent Trading Sessions ({sessions.length})</h2>
        </header>
        {sessions.length === 0 ? (
          <p className="ov-empty-msg">No trading sessions recorded yet.</p>
        ) : (
          <div className="mdt-table-wrap">
            <table className="mdt-table">
              <thead>
                <tr>
                  <th>Session</th>
                  <th>State</th>
                  <th>Budget</th>
                  <th>Magic #</th>
                  <th>Start (UTC)</th>
                  <th>End (UTC)</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.id}>
                    <td>#{s.id}</td>
                    <td>{s.state}</td>
                    <td>
                      {s.budget_amount.toFixed(2)} {s.budget_currency}
                    </td>
                    <td>#{s.magic_number}</td>
                    <td>{fmtUtc(s.scheduled_start_at)}</td>
                    <td>{fmtUtc(s.scheduled_end_at)}</td>
                    <td>{s.end_reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
