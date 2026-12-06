import { useCallback, useEffect, useMemo, useState } from "react";
import { playAnalysisChime, playLevelPlotPing, readSoundEnabled } from "./soundEffects";

type YearlyR = { year: number; r: number };

type S3EResearchBenchmark = {
  trial_number: number;
  strategy_id: string;
  protocol: string;
  window: string;
  trades: number;
  net_expectancy_r: number;
  total_r: number;
  win_rate_pct: number;
  profit_factor: number;
  max_drawdown_r: number;
  ci95_low_r: number;
  ci95_high_r: number;
  stress_2x_expectancy_r: number;
  stress_2x_profit_factor: number;
  matched_random_p95_r: number;
  positive_years: string;
  modern_2019_2025_pf: number;
  yearly_r: YearlyR[];
};

type S3ELiveEval = {
  strategy_id: string;
  instrument: string;
  source: string;
  evaluated_at: string;
  latest_h4_timestamp?: string;
  latest_d1_timestamp?: string;
  execution_mode: string;
  signal: "BUY_TRIGGER" | "WATCH_UPTREND" | "WATCH_AI_FILTERED" | "CASH_DOWNTREND" | "INSUFFICIENT_DATA";
  reason: string;
  h4_bars_loaded: number;
  d1_bars_loaded: number;
  ai_threshold: number;
  ai_win_probability: number | null;
  ai_approved: boolean;
  metrics: {
    h4_close: number;
    h4_donchian20_high: number;
    h4_atr14: number;
    h4_rsi14: number;
    atr_ratio: number;
    d1_close: number;
    d1_ema20: number;
    d1_trend_bullish: boolean;
    suggested_stop_loss: number;
    initial_risk_pts: number;
    max_hold_h4_bars: number;
  } | null;
  research_benchmark: S3EResearchBenchmark;
};

type PaperTradeLog = {
  id: string;
  timestamp: string;
  signal: string;
  entry: number;
  stopLoss: number;
  lots: number;
  riskUsd: number;
  aiProbPct: number | null;
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

const PAPER_LOG_KEY = "xau-s3e-paper-trades-v1";

function loadPaperLogs(): PaperTradeLog[] {
  try {
    const raw = window.localStorage.getItem(PAPER_LOG_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as PaperTradeLog[]) : [];
  } catch {
    return [];
  }
}

export default function S3EStrategyPanel({ authenticatedFetch }: Props) {
  const [data, setData] = useState<S3ELiveEval | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [capitalUsd, setCapitalUsd] = useState(10000);
  const [riskPct, setRiskPct] = useState(1.0);
  const [paperLogs, setPaperLogs] = useState<PaperTradeLog[]>(() => loadPaperLogs());

  const loadEvaluation = useCallback(
    async (withSound = false) => {
      setLoading(true);
      setError("");
      try {
        const resp = await authenticatedFetch("/api/v1/strategies/s3e/live-evaluation?source=mt5");
        if (!resp.ok) {
          throw new Error(`Unable to evaluate S3-E live state (HTTP ${resp.status}).`);
        }
        const json = (await resp.json()) as S3ELiveEval;
        setData(json);
        if (withSound) playAnalysisChime(readSoundEnabled());
      } catch (err) {
        setError(err instanceof Error ? err.message : "S3-E evaluation unavailable.");
      } finally {
        setLoading(false);
      }
    },
    [authenticatedFetch],
  );

  useEffect(() => {
    void loadEvaluation(false);
  }, [loadEvaluation]);

  const equitySvg = useMemo(() => {
    const yearly = data?.research_benchmark?.yearly_r;
    if (!yearly || yearly.length === 0) return null;
    let cum = 0;
    const pts = [{ year: yearly[0].year - 1, cum: 0 }];
    for (const row of yearly) {
      cum += row.r;
      pts.push({ year: row.year, cum });
    }
    const minY = Math.min(0, ...pts.map((p) => p.cum));
    const maxY = Math.max(10, ...pts.map((p) => p.cum));
    const W = 540;
    const H = 150;
    const padX = 16;
    const padY = 16;
    const spanY = Math.max(maxY - minY, 1);

    const coords = pts.map((p, idx) => {
      const x = padX + (idx / (pts.length - 1)) * (W - 2 * padX);
      const y = H - padY - ((p.cum - minY) / spanY) * (H - 2 * padY);
      return { x, y, ...p };
    });

    const linePath = coords.map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${(H - padY).toFixed(1)} L${coords[0].x.toFixed(1)},${(H - padY).toFixed(1)} Z`;
    const zeroY = H - padY - ((0 - minY) / spanY) * (H - 2 * padY);
    return { W, H, linePath, areaPath, zeroY, coords, finalCum: cum };
  }, [data]);

  const riskUsd = Math.max(1, (capitalUsd * riskPct) / 100);
  const stopPts = data?.metrics?.initial_risk_pts ?? 20;
  // Standard XAUUSD lot = 100 oz -> $1 move = $100 per 1.00 lot
  const suggestedLots = Math.max(0.01, Number((riskUsd / (stopPts * 100)).toFixed(2)));
  const projReturnUsd = data ? riskUsd * data.research_benchmark.total_r : 0;
  const projMaxDdUsd = data ? riskUsd * data.research_benchmark.max_drawdown_r : 0;

  function handleLogPaperTrade() {
    if (!data?.metrics) return;
    const entry: PaperTradeLog = {
      id: `pt-${Date.now()}`,
      timestamp: new Date().toISOString().slice(0, 19).replace("T", " ") + " UTC",
      signal: data.signal,
      entry: data.metrics.h4_close,
      stopLoss: data.metrics.suggested_stop_loss,
      lots: suggestedLots,
      riskUsd: Number(riskUsd.toFixed(2)),
      aiProbPct: data.ai_win_probability !== null ? Number((data.ai_win_probability * 100).toFixed(1)) : null,
    };
    const next = [entry, ...paperLogs].slice(0, 10);
    setPaperLogs(next);
    try {
      window.localStorage.setItem(PAPER_LOG_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota errors
    }
    playLevelPlotPing(readSoundEnabled());
  }

  const signalBadgeClass =
    data?.signal === "BUY_TRIGGER"
      ? "s3e-badge-buy"
      : data?.signal === "WATCH_UPTREND"
        ? "s3e-badge-watch"
        : "s3e-badge-cash";

  const signalLabel =
    data?.signal === "BUY_TRIGGER"
      ? "BUY SIGNAL ACTIVE"
      : data?.signal === "WATCH_UPTREND"
        ? "UPTREND · WATCHING BREAKOUT"
        : data?.signal === "WATCH_AI_FILTERED"
          ? "BREAKOUT · FILTERED BY AI"
          : data?.signal === "CASH_DOWNTREND"
            ? "100% CASH · DOWNTREND PROTECTION"
            : "AWAITING H4/D1 HISTORY";

  return (
    <section className="ov-panel s3e-panel" aria-label="Aurelia S3-E AI Strategy Engine">
      <header className="ov-panel-header">
        <div className="ov-title-row">
          <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
            auto_awesome
          </span>
          <h2 className="ov-panel-title">Aurelia S3-E · Long-Only H4/D1 + AI Meta-Labeler</h2>
          <span className="ov-pair-chip">TRIAL #8 · PF 1.73</span>
          <span className={`s3e-signal-badge ${signalBadgeClass}`}>{signalLabel}</span>
        </div>

        <button
          type="button"
          className="mdt-analyze-btn"
          onClick={() => void loadEvaluation(true)}
          disabled={loading}
        >
          <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">
            refresh
          </span>
          <span>{loading ? "Evaluating..." : "Re-Evaluate Live MT5"}</span>
        </button>
      </header>

      {error && (
        <p className="ov-empty-msg ov-text-negative" role="status">
          {error}
        </p>
      )}

      {data && (
        <>
          <p className="s3e-reason">{data.reason}</p>

          {/* Live Telemetry & AI Probability Grid */}
          <div className="s3e-live-grid">
            <div className="s3e-card">
              <span className="ov-label-sm">AI META-LABELER P(WIN)</span>
              <strong className={data.ai_approved ? "s3e-big ov-text-positive" : "s3e-big ov-text-gold"}>
                {data.ai_win_probability !== null ? `${(data.ai_win_probability * 100).toFixed(1)}%` : "—"}
              </strong>
              <div className="s3e-prob-track">
                <div
                  className={`s3e-prob-fill ${data.ai_approved ? "is-pass" : "is-wait"}`}
                  style={{ width: `${Math.min(100, (data.ai_win_probability ?? 0) * 100)}%` }}
                />
                <div
                  className="s3e-prob-cutoff"
                  style={{ left: `${data.ai_threshold * 100}%` }}
                  title={`Base-rate cutoff: ${(data.ai_threshold * 100).toFixed(1)}%`}
                />
              </div>
              <span className="ov-mono-xs ov-text-secondary">
                Cutoff: {(data.ai_threshold * 100).toFixed(1)}% · {data.ai_approved ? "AI APPROVED" : "BELOW CUTOFF"}
              </span>
            </div>

            <div className="s3e-card">
              <span className="ov-label-sm">H4 BREAKOUT STRUCTURE</span>
              <strong className="s3e-big ov-text-primary">
                {data.metrics ? `$${data.metrics.h4_close.toFixed(2)}` : "—"}
              </strong>
              <span className="ov-mono-xs ov-text-gold">
                Donchian(20) High: {data.metrics ? `$${data.metrics.h4_donchian20_high.toFixed(2)}` : "—"}
              </span>
              <span className="ov-mono-xs ov-text-secondary">
                RSI(14): {data.metrics ? data.metrics.h4_rsi14.toFixed(1) : "—"} · Vol Ratio: {data.metrics ? `${data.metrics.atr_ratio.toFixed(2)}x` : "—"}
              </span>
            </div>

            <div className="s3e-card">
              <span className="ov-label-sm">D1 MACRO REGIME</span>
              <strong className={data.metrics?.d1_trend_bullish ? "s3e-big ov-text-positive" : "s3e-big ov-text-negative"}>
                {data.metrics ? (data.metrics.d1_trend_bullish ? "BULLISH" : "CASH / BEAR") : "—"}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                D1 Close: {data.metrics ? `$${data.metrics.d1_close.toFixed(2)}` : "—"}
              </span>
              <span className="ov-mono-xs ov-text-secondary">
                D1 EMA(20): {data.metrics ? `$${data.metrics.d1_ema20.toFixed(2)}` : "—"}
              </span>
            </div>

            <div className="s3e-card">
              <span className="ov-label-sm">PAPER RISK &amp; TRAIL</span>
              <strong className="s3e-big ov-text-gold">
                SL {data.metrics ? `$${data.metrics.suggested_stop_loss.toFixed(2)}` : "—"}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                2.0× ATR(14): {data.metrics ? `$${data.metrics.initial_risk_pts.toFixed(2)}/oz` : "—"}
              </span>
              <span className="ov-mono-xs ov-text-secondary">
                Max Hold: {data.metrics?.max_hold_h4_bars ?? 30} H4 bars (5 days)
              </span>
            </div>
          </div>

          {/* Bottom 2-Col: Verified 16-Year Equity Curve + Interactive Paper-Trade Sizer */}
          <div className="s3e-bottom-grid">
            <div className="s3e-box">
              <div className="s3e-box-head">
                <span className="ov-body-medium ov-text-primary">
                  Verified 16-Year Purged Walk-Forward Equity Curve (2009–2024)
                </span>
                <span className="ov-mono-xs ov-text-positive">
                  +{data.research_benchmark.total_r}R · PF {data.research_benchmark.profit_factor} · DD {data.research_benchmark.max_drawdown_r}R
                </span>
              </div>

              {equitySvg && (
                <svg viewBox={`0 0 ${equitySvg.W} ${equitySvg.H}`} className="s3e-equity-svg" role="img" aria-label="S3-E 16-year Walk-Forward cumulative R equity curve">
                  <defs>
                    <linearGradient id="s3eFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#3FB984" stopOpacity="0.34" />
                      <stop offset="100%" stopColor="#3FB984" stopOpacity="0.02" />
                    </linearGradient>
                  </defs>
                  <line x1="16" x2={equitySvg.W - 16} y1={equitySvg.zeroY} y2={equitySvg.zeroY} stroke="#263443" strokeDasharray="3 3" />
                  <path d={equitySvg.areaPath} fill="url(#s3eFill)" />
                  <path d={equitySvg.linePath} fill="none" stroke="#3FB984" strokeWidth="2.2" />
                  {equitySvg.coords.map((c) => (
                    <circle key={c.year} cx={c.x} cy={c.y} r="2.6" fill="#D6B15E">
                      <title>{`${c.year}: ${c.cum >= 0 ? "+" : ""}${c.cum.toFixed(1)}R`}</title>
                    </circle>
                  ))}
                </svg>
              )}

              <div className="s3e-bench-strip">
                <span>Expectancy: <strong className="ov-text-positive">+{data.research_benchmark.net_expectancy_r}R</strong></span>
                <span>2× Cost Stress: <strong className="ov-text-positive">+{data.research_benchmark.stress_2x_expectancy_r}R (PF {data.research_benchmark.stress_2x_profit_factor})</strong></span>
                <span>Beats Random p95: <strong className="ov-text-gold">+{data.research_benchmark.matched_random_p95_r}R</strong></span>
                <span>Modern PF (2019–25): <strong className="ov-text-positive">{data.research_benchmark.modern_2019_2025_pf}</strong></span>
              </div>
            </div>

            <div className="s3e-box">
              <div className="s3e-box-head">
                <span className="ov-body-medium ov-text-primary">Paper-Trade Position Sizer (Read-Only)</span>
                <span className="ov-mono-xs ov-text-gold">NO LIVE ORDERS</span>
              </div>

              <div className="s3e-sizer-inputs">
                <label className="s3e-field">
                  <span className="ov-label-sm">ACCOUNT CAPITAL (USD)</span>
                  <input
                    type="number"
                    min={500}
                    step={500}
                    className="mdt-input"
                    value={capitalUsd}
                    onChange={(e) => setCapitalUsd(Math.max(100, Number(e.target.value) || 1000))}
                  />
                </label>
                <label className="s3e-field">
                  <span className="ov-label-sm">RISK PER TRADE (%)</span>
                  <input
                    type="number"
                    min={0.25}
                    max={3}
                    step={0.25}
                    className="mdt-input"
                    value={riskPct}
                    onChange={(e) => setRiskPct(Math.max(0.1, Math.min(5, Number(e.target.value) || 1)))}
                  />
                </label>
              </div>

              <div className="s3e-sizer-stats">
                <div>
                  <span className="ov-label-sm">1R RISK</span>
                  <strong className="ov-mono-md ov-text-primary">${riskUsd.toFixed(0)}</strong>
                </div>
                <div>
                  <span className="ov-label-sm">SUGGESTED LOT</span>
                  <strong className="ov-mono-md ov-text-gold">{suggestedLots.toFixed(2)} lots</strong>
                </div>
                <div>
                  <span className="ov-label-sm">16Y SIM NET</span>
                  <strong className="ov-mono-md ov-text-positive">+${projReturnUsd.toFixed(0)}</strong>
                </div>
                <div>
                  <span className="ov-label-sm">MAX DD (SIM)</span>
                  <strong className="ov-mono-md ov-text-negative">-${projMaxDdUsd.toFixed(0)}</strong>
                </div>
              </div>

              <button
                type="button"
                className="aq-btn-full"
                onClick={handleLogPaperTrade}
                disabled={!data.metrics}
              >
                Log Simulated Paper Snapshot ({suggestedLots.toFixed(2)} lots · Read-Only)
              </button>

              {paperLogs.length > 0 && (
                <div className="s3e-paper-list">
                  {paperLogs.slice(0, 3).map((item) => (
                    <div key={item.id} className="s3e-paper-row">
                      <span className="ov-mono-xs ov-text-secondary">{item.timestamp}</span>
                      <span className="ov-mono-xs ov-text-primary">
                        Entry ${item.entry.toFixed(2)} · SL ${item.stopLoss.toFixed(2)} · {item.lots} lots
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
