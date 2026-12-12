import { useState } from "react";

type RegimeRow = {
  period: string;
  trades: number;
  netExpR: string;
  totalR: string;
  pf: string;
};

type StrategyDisclosure = {
  id: string;
  name: string;
  trials: string;
  status: "UNVALIDATED";
  sample: string;
  netExpR: string;
  pf: string;
  maxDdR: string;
  dsr: string;
  aiAuc: string;
  failedGates: string[];
  regimes: RegimeRow[];
  note: string;
};

const DISCLOSURES: StrategyDisclosure[] = [
  {
    id: "adaptive_ai_router",
    name: "Adaptive AI Multi-Strategy Router (Live Engine · 6 Regimes)",
    trials: "Live Demo Integration (Pending Full Walk-Forward Audit)",
    status: "UNVALIDATED",
    sample: "Live Demo Only",
    netExpR: "Pending OOS audit",
    pf: "Pending",
    maxDdR: "Protected by daily loss cap & 3-stage profit-lock",
    dsr: "N/A (not yet backtested across 2009–2025)",
    aiAuc: "Rule + Regime Router",
    failedGates: [
      "Not yet audited across full 16.5-year multi-timeframe tick dataset",
      "No real-market strategy guarantees a 90% win rate; uses positive R:R + 3-stage profit-lock instead",
    ],
    regimes: [],
    note: "Dynamically routes between S3-E H4 Donchian(20), S4-A H1 Volatility Breakout, 3-TF Trend, Plan A Pullback-to-Value, Plan B M5+M1 Breakout, and Plan C S/R Mean-Reversion with 3-stage profit-lock trailing stop (+0.45R BE, +0.85R -> +0.40R, +1.25R -> +0.80R).",
  },
  {
    id: "m5_intraday",
    name: "M5/M15 Intraday Baseline (Live Engine)",
    trials: "Trials #10–#12",
    status: "UNVALIDATED",
    sample: "14,292 trades (Model A) / 636 trades (Model C + AI)",
    netExpR: "-0.0612R (A) / -0.0294R (C)",
    pf: "0.91 (A) / 0.94 (C)",
    maxDdR: "Negative expectancy",
    dsr: "N/A (negative)",
    aiAuc: "0.485 (worse than random)",
    failedGates: ["Primary Expectancy <= 0", "Cost Resilience", "AI OOS AUC < 0.50"],
    regimes: [],
    note: "Historical M5 intraday execution lost money after spreads and noise. Provided solely as a Demo-only execution harness.",
  },
  {
    id: "s3e_h4",
    name: "S3-E H4 Donchian(20) + L2-LR Meta-Label (Research Only)",
    trials: "Trials #8 & #13 (2009–2025)",
    status: "UNVALIDATED",
    sample: "232 trades (16.5 yrs)",
    netExpR: "+0.2305R (+53.47R total)",
    pf: "1.73",
    maxDdR: "5.53R",
    dsr: "0.8860 at N=13 (FAIL < 0.95)",
    aiAuc: "0.5275 [0.471, 0.583] (crosses 0.50)",
    failedGates: [
      "G3: DSR(N=13) = 0.886 < 0.95",
      "Post-hoc Long-Only (after Trial #7 short split -0.175R)",
      "Top 10 trades = 84.4% of total profit",
      "3x tick spread CI crosses zero [-0.008, +0.300]",
    ],
    regimes: [
      { period: "2009–2011 (Bull)", trades: 51, netExpR: "+0.2547R", totalR: "+12.99R", pf: "1.85" },
      { period: "2012–2015 (Bear)", trades: 30, netExpR: "-0.0774R", totalR: "-2.32R", pf: "0.80" },
      { period: "2016–2018 (Sideways)", trades: 41, netExpR: "-0.0221R", totalR: "-0.91R", pf: "0.93" },
      { period: "2019–2023 (Macro Bull)", trades: 83, netExpR: "+0.2981R", totalR: "+24.74R", pf: "1.89" },
      { period: "2024–2025 (Breakout Bull)", trades: 27, netExpR: "+0.7025R", totalR: "+18.97R", pf: "4.06" },
    ],
    note: "Failed pre-registered confirmation (Trial #13). Locked 2026-04-01→2026-11-28 partition was not touched.",
  },
  {
    id: "s4a_h1",
    name: "S4-A Bidirectional H1 Volatility Breakout (Research Only)",
    trials: "Trial #14 (2009–2025)",
    status: "UNVALIDATED",
    sample: "941 trades (16.5 yrs)",
    netExpR: "+0.0746R (+70.19R total)",
    pf: "1.17",
    maxDdR: "36.43R",
    dsr: "0.5492 at N=14 (FAIL < 0.95)",
    aiAuc: "Rule-based (no AI)",
    failedGates: [
      "G2: Below matched random p95 (+0.0746R < +0.0964R)",
      "G3: Bootstrap 95% CI crosses zero [-0.0085R, +0.1707R]",
      "G4: DSR(N=14) = 0.549 < 0.95",
      "G5: Ex-best-year (2013) CI crosses zero",
      "G6: 2x tick cost CI crosses zero [-0.0529R, +0.1273R]",
    ],
    regimes: [
      { period: "2009–2011 (Bull)", trades: 177, netExpR: "+0.0728R", totalR: "+12.89R", pf: "1.18" },
      { period: "2012–2015 (Bear)", trades: 216, netExpR: "+0.1220R", totalR: "+26.35R", pf: "1.29" },
      { period: "2016–2018 (Sideways)", trades: 182, netExpR: "+0.0628R", totalR: "+11.43R", pf: "1.15" },
      { period: "2019–2023 (Macro Bull)", trades: 278, netExpR: "+0.0115R", totalR: "+3.19R", pf: "1.02" },
      { period: "2024–2025 (Breakout Bull)", trades: 88, netExpR: "+0.1855R", totalR: "+16.32R", pf: "1.43" },
    ],
    note: "Edge too thin relative to drawdown (36.4R) and trading costs.",
  },
  {
    id: "s4b_d1",
    name: "S4-B Bidirectional D1 20/10 Macro Trend (Research Only)",
    trials: "Trial #15 (2009–2025)",
    status: "UNVALIDATED",
    sample: "140 trades (avg hold 23.9d)",
    netExpR: "+0.0466R (+6.52R total)",
    pf: "1.12",
    maxDdR: "9.38R",
    dsr: "0.1430 at N=15 (FAIL < 0.95)",
    aiAuc: "Rule-based (no AI)",
    failedGates: [
      "G1: Below matched random p95 (+0.0466R < +0.1301R)",
      "G2: Quarter-block CI crosses zero [-0.1174R, +0.2146R]",
      "G3: DSR(N=15) = 0.143 < 0.95",
      "G4: Ex-best-year CI crosses zero",
      "G5: Short split lost -0.1996R (PF 0.55)",
    ],
    regimes: [
      { period: "2009–2011 (Bull)", trades: 28, netExpR: "-0.0024R", totalR: "-0.07R", pf: "0.99" },
      { period: "2012–2015 (Bear)", trades: 33, netExpR: "+0.0252R", totalR: "+0.83R", pf: "1.06" },
      { period: "2016–2018 (Sideways)", trades: 27, netExpR: "-0.0352R", totalR: "-0.95R", pf: "0.93" },
      { period: "2019–2023 (Macro Bull)", trades: 39, netExpR: "+0.0850R", totalR: "+3.31R", pf: "1.25" },
      { period: "2024–2025 (Breakout Bull)", trades: 13, netExpR: "+0.2611R", totalR: "+3.39R", pf: "1.69" },
    ],
    note: "Overnight CFD swap financing + short-side losses erased overall edge.",
  },
];

export default function StrategyDisclosurePanel() {
  const [expandedId, setExpandedId] = useState<string>("s3e_h4");

  return (
    <article
      className="ov-panel"
      style={{ padding: "18px 20px", borderLeft: "3px solid #d19a66" }}
      aria-label="Strategy Validation Disclosure"
    >
      <header className="ov-panel-header" style={{ marginBottom: "12px" }}>
        <div>
          <h3 className="ov-panel-title" style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            <span>Strategy Validation Disclosure</span>
            <span className="ov-badge ov-badge-amber">ALL STRATEGIES UNVALIDATED · DEMO ONLY</span>
          </h3>
          <p className="ov-body-md ov-text-secondary" style={{ marginTop: "4px" }}>
            No strategy in this repository has passed pre-registered statistical confirmation across 15 audited trials
            (2009–2025 real XAUUSD data). This software makes <strong>no profit claims</strong> and is locked to{" "}
            <strong>MT5 Demo accounts</strong> by default.
          </p>
        </div>
      </header>

      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        {DISCLOSURES.map((s) => {
          const isOpen = expandedId === s.id;
          return (
            <div
              key={s.id}
              style={{
                border: "1px solid rgba(255,255,255,0.08)",
                borderRadius: "8px",
                padding: "12px 14px",
                background: "rgba(11,16,23,0.45)",
              }}
            >
              <button
                type="button"
                onClick={() => setExpandedId(isOpen ? "" : s.id)}
                style={{
                  width: "100%",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  background: "transparent",
                  border: "none",
                  color: "inherit",
                  cursor: "pointer",
                  padding: 0,
                  textAlign: "left",
                  gap: "12px",
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                    <strong className="ov-body-md">{s.name}</strong>
                    <span className="ov-badge ov-badge-red">{s.status}</span>
                    <span className="ov-mono-xs ov-text-secondary">{s.trials}</span>
                  </div>
                  <div className="ov-mono-xs ov-text-secondary" style={{ marginTop: "4px" }}>
                    Sample: {s.sample} · Net Exp: {s.netExpR} · PF: {s.pf} · DSR: {s.dsr}
                  </div>
                </div>
                <span className="ov-mono-xs ov-text-secondary">{isOpen ? "Hide ▲" : "Details ▼"}</span>
              </button>

              {isOpen && (
                <div style={{ marginTop: "12px", paddingTop: "10px", borderTop: "1px solid rgba(255,255,255,0.06)" }}>
                  <div className="ov-mono-xs ov-text-secondary" style={{ marginBottom: "8px" }}>
                    Max DD: {s.maxDdR} · AI OOS AUC: {s.aiAuc}
                  </div>
                  <div style={{ marginBottom: "10px" }}>
                    <span className="ov-label-sm">FAILED PRE-REGISTERED GATES</span>
                    <ul style={{ margin: "4px 0 0 18px", padding: 0 }} className="ov-mono-xs ov-text-negative">
                      {s.failedGates.map((g) => (
                        <li key={g}>{g}</li>
                      ))}
                    </ul>
                  </div>

                  {s.regimes.length > 0 && (
                    <div style={{ overflowX: "auto", marginBottom: "8px" }}>
                      <span className="ov-label-sm">PER-PERIOD / PER-REGIME RESULTS (2009–2025)</span>
                      <table className="ov-table" style={{ width: "100%", marginTop: "6px" }}>
                        <thead>
                          <tr>
                            <th>Period / Regime</th>
                            <th>Trades</th>
                            <th>Net Exp (R)</th>
                            <th>Total R</th>
                            <th>PF</th>
                          </tr>
                        </thead>
                        <tbody>
                          {s.regimes.map((r) => (
                            <tr key={r.period}>
                              <td className="ov-mono-xs">{r.period}</td>
                              <td className="ov-mono-xs">{r.trades}</td>
                              <td className="ov-mono-xs">{r.netExpR}</td>
                              <td className="ov-mono-xs">{r.totalR}</td>
                              <td className="ov-mono-xs">{r.pf}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <p className="ov-mono-xs ov-text-secondary" style={{ margin: 0 }}>
                    {s.note}
                  </p>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </article>
  );
}
