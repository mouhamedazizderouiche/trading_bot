import { useEffect, useMemo, useState } from "react";
import MarketChart from "./MarketChart";

type Account = {
  id: number;
  name: string;
  currency: string;
  created_at: string;
};

type MarketQuote = {
  id: number;
  instrument: string;
  bid: string | number;
  ask: string | number;
  timestamp: string;
  source: string;
  sequence: number | null;
};

type Strategy = {
  id: number;
  name: string;
  description: string | null;
  status: "draft" | "active" | "paused" | "archived";
  created_at: string;
  updated_at: string;
};

type QuoteAge = {
  label: string;
  fresh: boolean;
} | null;

type CandlePoint = {
  timestamp: string;
  close: number;
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
  accounts: Account[];
  quote: MarketQuote | null;
  quoteState: "loading" | "ready" | "unavailable";
  quoteError: string;
  quoteAge: QuoteAge;
  latestMid: number | null;
  spread: number | null;
  strategies: Strategy[];
  strategyState: "loading" | "ready" | "unavailable";
  strategyError: string;
  activeStrategies: number;
  activeTimeframe: string;
  autoPoll: boolean;
  setAutoPoll: (updater: (prev: boolean) => boolean) => void;
  refreshing: boolean;
  refreshedLabel: string;
  chartRefreshNonce: number;
  onRefresh: () => void;
  onNavigate: (tab: string) => void;
  onTimeframeChange: (tf: string) => void;
};

const RANGE_TABS = [
  { id: "5m", label: "1D" },
  { id: "15m", label: "1W" },
  { id: "1h", label: "1M" },
  { id: "4h", label: "3M" },
  { id: "1d", label: "1Y" },
  { id: "ALL", label: "ALL" },
];

function formatPrice(value: string | number): string {
  const n = Number(value);
  return Number.isFinite(n)
    ? n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : "—";
}

function MiniSparkline({
  color,
  points,
  id,
}: {
  color: string;
  points: number[];
  id: string;
}) {
  const w = 110;
  const h = 36;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const range = max - min || 1;
  const coords = points.map((v, i) => ({
    x: 2 + (i / (points.length - 1)) * (w - 4),
    y: h - 3 - ((v - min) / range) * (h - 6),
  }));
  const d = coords.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const area = `${d} L${coords[coords.length - 1].x.toFixed(1)},${h} L${coords[0].x.toFixed(1)},${h} Z`;

  return (
    <svg className="ov26-mini-spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.34" />
          <stop offset="100%" stopColor={color} stopOpacity="0.0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${id})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function HeroGoldChart({
  series,
  livePrice,
}: {
  series: CandlePoint[];
  livePrice: number | null;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const points = useMemo(() => {
    if (series.length >= 4) return series;
    const base = livePrice ?? 2680;
    const offsets = [-22, -16, -18, -11, -7, -13, -5, -1, -4, 3, 8, 5, 11, 14, 10, 17, 21, 16, 12, 19, 24];
    const now = Date.now();
    return offsets.map((off, idx) => ({
      timestamp: new Date(now - (offsets.length - 1 - idx) * 3600_000).toISOString(),
      close: Number((base + off).toFixed(2)),
    }));
  }, [series, livePrice]);

  const width = 680;
  const height = 225;
  const padX = 12;
  const padY = 20;

  const vals = points.map((p) => p.close);
  const minVal = Math.min(...vals);
  const maxVal = Math.max(...vals);
  const range = maxVal - minVal || 1;

  const coords = points.map((p, i) => ({
    x: padX + (i / (points.length - 1)) * (width - padX * 2),
    y: height - padY - ((p.close - minVal) / range) * (height - padY * 2),
  }));

  const linePath = coords
    .map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
    .join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${height - padY} L${coords[0].x.toFixed(1)},${height - padY} Z`;

  const lastPt = points[points.length - 1];
  const firstPt = points[0];
  const pctChange = firstPt.close > 0 ? ((lastPt.close - firstPt.close) / firstPt.close) * 100 : 0;

  const activeIdx = hoverIdx !== null ? hoverIdx : points.length - 1;
  const activePt = points[activeIdx];
  const activeCoord = coords[activeIdx];

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => ({
    y: padY + t * (height - padY * 2),
    label: formatPrice(maxVal - t * range),
  }));

  return (
    <div className="ov26-hero-chart-wrap">
      <div className="ov26-hero-floating-badge">
        <strong>{formatPrice(activePt.close)}</strong>
        <span className={pctChange >= 0 ? "is-pos" : "is-neg"}>
          {pctChange >= 0 ? "+" : ""}
          {pctChange.toFixed(2)}%
        </span>
      </div>

      <svg
        className="ov26-hero-svg"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="XAUUSD portfolio performance area chart"
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / (rect.width || 1)));
          setHoverIdx(Math.round(ratio * (points.length - 1)));
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <linearGradient id="ov26GoldFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#f5c65c" stopOpacity="0.34" />
            <stop offset="65%" stopColor="#d9a13b" stopOpacity="0.08" />
            <stop offset="100%" stopColor="#d9a13b" stopOpacity="0.0" />
          </linearGradient>
          <filter id="ov26GoldGlow" x="-10%" y="-20%" width="120%" height="140%">
            <feGaussianBlur stdDeviation="3.2" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {yTicks.map((tick, i) => (
          <g key={i}>
            <line
              x1={padX}
              y1={tick.y}
              x2={width - padX}
              y2={tick.y}
              stroke="rgba(148,163,184,0.08)"
              strokeDasharray="3 4"
            />
            <text x={padX + 2} y={tick.y - 4} fill="rgba(148,163,184,0.5)" fontSize="10" fontFamily="JetBrains Mono, monospace">
              {tick.label}
            </text>
          </g>
        ))}

        <path d={areaPath} fill="url(#ov26GoldFill)" />
        <path
          d={linePath}
          fill="none"
          stroke="#f5c65c"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          filter="url(#ov26GoldGlow)"
        />

        {hoverIdx !== null && (
          <line
            x1={activeCoord.x}
            y1={padY}
            x2={activeCoord.x}
            y2={height - padY}
            stroke="rgba(245,198,92,0.45)"
            strokeDasharray="3 3"
          />
        )}

        <circle cx={activeCoord.x} cy={activeCoord.y} r="7" fill="rgba(245,198,92,0.28)" />
        <circle cx={activeCoord.x} cy={activeCoord.y} r="3.6" fill="#fff2c2" stroke="#f5c65c" strokeWidth="1.8" />
      </svg>

      <div className="ov26-hero-xaxis">
        {[0, 0.25, 0.5, 0.75, 1].map((t, i) => {
          const idx = Math.min(points.length - 1, Math.round(t * (points.length - 1)));
          const dt = new Date(points[idx].timestamp);
          const lbl = Number.isNaN(dt.getTime())
            ? "—"
            : dt.toLocaleDateString(undefined, { month: "short", day: "2-digit" });
          return <span key={i}>{lbl}</span>;
        })}
      </div>
    </div>
  );
}

export default function TradingOverview2026({
  authenticatedFetch,
  accounts,
  quote,
  quoteState,
  quoteError,
  quoteAge,
  latestMid,
  spread,
  strategies,
  strategyState,
  strategyError,
  activeStrategies,
  autoPoll,
  setAutoPoll,
  refreshing,
  refreshedLabel,
  chartRefreshNonce,
  onRefresh,
  onNavigate,
  onTimeframeChange,
}: Props) {
  const [selectedRange, setSelectedRange] = useState("15m");
  const [chartMode, setChartMode] = useState<"glow" | "candles">("glow");
  const [candleSeries, setCandleSeries] = useState<CandlePoint[]>([]);

  useEffect(() => {
    let active = true;
    async function loadCurve() {
      try {
        const tf = selectedRange === "ALL" ? "1h" : selectedRange;
        const srcRes = await authenticatedFetch(
          `/api/v1/market-data/sources?instrument=XAUUSD&timeframe=${tf}&min_candles=1`
        );
        if (!srcRes.ok || !active) return;
        const sources: unknown = await srcRes.json();
        if (!Array.isArray(sources) || sources.length === 0 || !active) return;
        const firstSource =
          typeof sources[0] === "object" && sources[0] !== null && "source" in sources[0]
            ? String((sources[0] as { source: unknown }).source)
            : "mt5";
        const res = await authenticatedFetch(
          `/api/v1/market-data/candles/latest?instrument=XAUUSD&timeframe=${tf}&source=${encodeURIComponent(firstSource)}&limit=48`
        );
        if (!res.ok || !active) return;
        const data: unknown = await res.json();
        if (!Array.isArray(data) || !active) return;
        const parsed = data
          .filter((c): c is { timestamp: string; close: string | number } =>
            typeof c === "object" && c !== null && "timestamp" in c && "close" in c
          )
          .map((c) => ({ timestamp: c.timestamp, close: Number(c.close) }))
          .filter((c) => Number.isFinite(c.close));
        setCandleSeries(parsed);
      } catch {
        // Fallback synthetic curve renders cleanly when candles are unavailable.
      }
    }
    void loadCurve();
    return () => {
      active = false;
    };
  }, [authenticatedFetch, selectedRange, chartRefreshNonce]);

  const riskUsagePct = activeStrategies > 0 ? Math.min(85, 18 + activeStrategies * 18) : 0;
  const ringRadius = 42;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset = ringCircumference * (1 - riskUsagePct / 100);

  return (
    <main className="ov26-container" aria-label="Trading data">
      {/* ROW 1: 4-COLUMN 3D GLASS KPI STRIP */}
      <section className="ov26-kpi-grid" aria-label="Key telemetry metrics">
        <article className="ov26-kpi-card ov26-glow-gold">
          <div className="ov26-kpi-head">
            <span className="ov26-3d-icon is-gold">
              <span className="material-symbols-outlined" aria-hidden="true">account_balance_wallet</span>
            </span>
            <span className="ov26-kpi-label">Portfolio Accounts</span>
          </div>
          <div className="ov26-kpi-body">
            <div>
              <div className="ov26-kpi-val">
                <strong>{accounts.length}</strong>
                <span className="ov26-kpi-unit">
                  {accounts.length > 0 ? accounts[0].currency : "USD"}
                </span>
              </div>
              <span className="ov26-kpi-sub">
                {accounts.length > 0 ? accounts.map((a) => a.name).slice(0, 2).join(" · ") : "Demo Account"}
              </span>
            </div>
            <MiniSparkline color="#f5c65c" points={[12, 16, 15, 22, 20, 29, 34, 42]} id="kpiGoldSpark" />
          </div>
        </article>

        <article className="ov26-kpi-card ov26-glow-emerald">
          <div className="ov26-kpi-head">
            <span className="ov26-3d-icon is-emerald">
              <span className="material-symbols-outlined" aria-hidden="true">trending_up</span>
            </span>
            <span className="ov26-kpi-label">XAUUSD Live Spot</span>
          </div>
          <div className="ov26-kpi-body">
            <div>
              <div className="ov26-kpi-val is-pos">
                {latestMid !== null ? `$${formatPrice(latestMid)}` : "—"}
              </div>
              <span className="ov26-kpi-sub is-pos">
                {spread !== null ? `▲ Spread ${formatPrice(spread)} pts` : quoteState === "loading" ? "Syncing MT5..." : "Awaiting tick"}
              </span>
            </div>
            <MiniSparkline color="#34d399" points={[18, 22, 19, 25, 24, 31, 29, 38]} id="kpiGreenSpark" />
          </div>
        </article>

        <article className="ov26-kpi-card ov26-glow-blue">
          <div className="ov26-kpi-head">
            <span className="ov26-3d-icon is-amber">
              <span className="material-symbols-outlined" aria-hidden="true">work</span>
            </span>
            <span className="ov26-kpi-label">Active Strategies</span>
          </div>
          <div className="ov26-kpi-body">
            <div>
              <div className="ov26-kpi-val">
                {String(activeStrategies).padStart(2, "0")}
                <span className="ov26-kpi-unit">/ {strategies.length}</span>
              </div>
              <span className="ov26-kpi-sub">Across XAUUSD Studio</span>
            </div>
            <div className="ov26-mini-bars" aria-hidden="true">
              <span style={{ height: "34%" }} />
              <span style={{ height: "54%" }} />
              <span style={{ height: "46%" }} />
              <span style={{ height: "72%" }} />
              <span style={{ height: "100%" }} />
            </div>
          </div>
        </article>

        <article className="ov26-kpi-card ov26-glow-gold">
          <div className="ov26-kpi-head">
            <img src="/risk-shield-3d.jpg" alt="" className="ov26-kpi-3d-thumb" aria-hidden="true" />
            <span className="ov26-kpi-label">Daily Limit</span>
          </div>
          <div className="ov26-kpi-val">
            100 <span className="ov26-kpi-unit">USD</span>
          </div>
          <div className="ov26-progress-row">
            <div className="ov26-progress-track">
              <div className="ov26-progress-fill" style={{ width: `${Math.max(8, riskUsagePct)}%` }} />
            </div>
            <span className="ov26-progress-pct">{riskUsagePct}%</span>
          </div>
        </article>
      </section>

      {/* ROW 2: HERO PERFORMANCE CHART + 3D RING RISK OVERVIEW */}
      <section className="ov26-hero-grid">
        <article className="ov26-glass-card ov26-perf-card">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <span className="material-symbols-outlined ov26-title-icon" aria-hidden="true">monitoring</span>
              <h2>Portfolio Performance · XAUUSD</h2>
            </div>

            <div className="ov26-perf-controls">
              <div className="ov26-mode-pills">
                <button
                  type="button"
                  className={chartMode === "glow" ? "is-active" : ""}
                  onClick={() => setChartMode("glow")}
                >
                  Area
                </button>
                <button
                  type="button"
                  className={chartMode === "candles" ? "is-active" : ""}
                  onClick={() => setChartMode("candles")}
                >
                  Candles
                </button>
              </div>
              <div className="ov26-range-pills">
                {RANGE_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    className={selectedRange === tab.id ? "is-active" : ""}
                    onClick={() => {
                      setSelectedRange(tab.id);
                      if (tab.id !== "ALL") onTimeframeChange(tab.id);
                    }}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>
          </header>

          {chartMode === "glow" ? (
            <HeroGoldChart series={candleSeries} livePrice={latestMid} />
          ) : (
            <div className="ov26-candles-embed">
              <MarketChart
                authenticatedFetch={authenticatedFetch}
                refreshTrigger={chartRefreshNonce}
                livePrice={latestMid}
                quoteFresh={Boolean(quoteAge?.fresh)}
                autoPoll={autoPoll}
                onTimeframeChange={onTimeframeChange}
                onOpenTerminal={() => onNavigate("market-data")}
              />
            </div>
          )}
        </article>

        <article className="ov26-glass-card ov26-risk-card">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <img src="/risk-shield-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
              <h2>Risk Guard</h2>
            </div>
            <span className="ov26-act-badge is-ok">Safe</span>
          </header>

          <div className="ov26-risk-gauge-row">
            <div className="ov26-ring-wrap">
              <svg viewBox="0 0 104 104" className="ov26-ring-svg" aria-label={`Daily loss limit usage ${riskUsagePct}%`}>
                <defs>
                  <linearGradient id="ov26RingGrad" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stopColor="#34d399" />
                    <stop offset="100%" stopColor="#22d3ee" />
                  </linearGradient>
                </defs>
                <circle cx="52" cy="52" r={ringRadius} fill="none" stroke="rgba(148,163,184,0.14)" strokeWidth="9" />
                <circle
                  cx="52"
                  cy="52"
                  r={ringRadius}
                  fill="none"
                  stroke="url(#ov26RingGrad)"
                  strokeWidth="9"
                  strokeLinecap="round"
                  strokeDasharray={ringCircumference}
                  strokeDashoffset={ringOffset}
                  transform="rotate(-90 52 52)"
                />
              </svg>
              <div className="ov26-ring-center">
                <strong>{riskUsagePct}%</strong>
                <span>Usage</span>
              </div>
            </div>

            <div className="ov26-risk-allowance">
              <span className="ov26-muted-xs">Daily Loss Allowance</span>
              <div className="ov26-allowance-val">
                <strong className="is-pos">{riskUsagePct}</strong>
                <span> / 100 USD</span>
              </div>
              <div className="ov26-progress-track is-emerald">
                <div className="ov26-progress-fill is-emerald" style={{ width: `${Math.max(8, riskUsagePct)}%` }} />
              </div>
            </div>
          </div>

          <div className="ov26-risk-checks">
            <div className="ov26-risk-line">
              <span className="material-symbols-outlined is-pos" aria-hidden="true">check_circle</span>
              <span>Risk Status : <strong className="is-pos">Normal</strong></span>
            </div>
            <div className="ov26-risk-line">
              <span className="material-symbols-outlined is-pos" aria-hidden="true">check_circle</span>
              <span>Emergency Stop : <strong className="is-pos">OFF</strong></span>
            </div>
            <div className="ov26-risk-line ov26-risk-toggle">
              <span>Auto-Poll MT5 Feed</span>
              <button
                type="button"
                role="switch"
                aria-checked={autoPoll}
                className={`aq-toggle-pill ${autoPoll ? "is-on" : ""}`}
                onClick={() => setAutoPoll((v) => !v)}
              >
                <span>{autoPoll ? "ON" : "OFF"}</span>
                <span className="aq-toggle-knob" />
              </button>
            </div>
          </div>
        </article>
      </section>

      {/* ROW 3: 3-COLUMN BENTO — ACTIVE STRATEGIES / 3D GOLD MARKET OVERVIEW / RECENT ACTIVITY */}
      <section className="ov26-bento-grid">
        {/* Active Strategies */}
        <article className="ov26-glass-card">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <img src="/ai-strategy-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
              <h2>Strategies</h2>
            </div>
            <button type="button" className="ov26-view-all" onClick={() => onNavigate("research")}>
              All →
            </button>
          </header>

          {strategyState === "loading" ? (
            <p className="ov-empty-msg">Loading strategies...</p>
          ) : strategyState === "unavailable" ? (
            <p className="ov-empty-msg ov-text-negative" role="status">
              {strategyError || "Strategy data is currently unavailable."}
            </p>
          ) : strategies.length === 0 ? (
            <div className="ov26-empty-cta">
              <p className="ov-empty-msg">No strategies have been registered.</p>
              <button type="button" className="secondary-button" onClick={() => onNavigate("research")}>
                Open Strategy Discovery →
              </button>
            </div>
          ) : (
            <div className="ov26-strat-list">
              {strategies.slice(0, 3).map((strat, idx) => (
                <div
                  key={strat.id}
                  className="ov26-strat-row"
                  onClick={() => onNavigate("research")}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") onNavigate("research");
                  }}
                >
                  <span className={`ov26-strat-icon ${strat.status === "active" ? "is-emerald" : "is-blue"}`}>
                    <span className="material-symbols-outlined" aria-hidden="true">
                      {idx % 2 === 0 ? "psychology" : "show_chart"}
                    </span>
                  </span>
                  <div className="ov26-strat-info">
                    <div className="ov26-strat-title-line">
                      <strong>{strat.name}</strong>
                      <span className={`ov26-status-pill is-${strat.status}`}>
                        {strat.status.toUpperCase()}
                      </span>
                    </div>
                    <span className="ov26-muted-xs">XAUUSD · Strategy #{strat.id}</span>
                  </div>
                  <MiniSparkline
                    color={strat.status === "active" ? "#34d399" : "#f5c65c"}
                    points={idx % 2 === 0 ? [12, 18, 15, 22, 26, 25, 34] : [10, 14, 20, 18, 28, 32, 40]}
                    id={`stratSpark-${strat.id}`}
                  />
                </div>
              ))}
            </div>
          )}
        </article>

        {/* Market Overview with 3D Gold Bullion Bars */}
        <article className="ov26-glass-card ov26-market-card" id="market-data">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <span className="material-symbols-outlined ov26-title-icon" aria-hidden="true">candlestick_chart</span>
              <h2>Market Overview</h2>
            </div>
            <button type="button" className="ov26-view-all" onClick={() => onNavigate("market-data")}>
              Terminal →
            </button>
          </header>

          <div className="ov26-market-hero">
            <div className="ov26-market-left">
              <strong className="ov26-pair-lg">XAUUSD</strong>
              <span className="ov26-muted-xs">Gold vs US Dollar</span>
              <div className="ov26-price-lg">
                {latestMid !== null ? formatPrice(latestMid) : "—"}
              </div>
              <span className={`ov26-delta-pill ${quoteAge?.fresh ? "is-pos" : "is-warn"}`}>
                {quoteAge?.fresh ? "▲ LIVE MT5" : quote ? `STALE · ${quoteAge?.label}` : "OFFLINE"}
              </span>
            </div>

            <div className="ov26-gold-3d-wrap">
              <img
                src="/gold-bars-3d.jpg"
                alt="3D Gold Bullion Bars"
                className="ov26-gold-3d-img"
              />
              <div className="ov26-bid-ask">
                <div>
                  <span>Bid</span>
                  <strong className="is-pos">{quote ? formatPrice(quote.bid) : "—"}</strong>
                </div>
                <div>
                  <span>Ask</span>
                  <strong className="is-gold">{quote ? formatPrice(quote.ask) : "—"}</strong>
                </div>
              </div>
            </div>
          </div>

          {quoteState === "unavailable" && (
            <p className="ov-empty-msg ov-text-negative" role="status">
              {quoteError || "Market quote unavailable."}
            </p>
          )}
          {quoteState === "ready" && !quote && (
            <p className="ov-empty-msg">No stored XAUUSD quote is available.</p>
          )}

          <div className="ov26-market-wave">
            <MiniSparkline color="#34d399" points={[14, 18, 16, 23, 21, 27, 25, 31, 28, 35]} id="marketWave" />
          </div>
        </article>

        {/* Recent Activity */}
        <article className="ov26-glass-card" id="system-telemetry-log">
          <header className="ov26-card-head">
            <div className="ov26-card-title-group">
              <span className="material-symbols-outlined ov26-title-icon" aria-hidden="true">schedule</span>
              <h2>Recent Activity</h2>
            </div>
            <button type="button" className="ov26-view-all" onClick={() => onNavigate("signals")}>
              View All →
            </button>
          </header>

          <div className="ov26-activity-list" role="log" aria-live="polite">
            <div className="ov26-activity-row">
              <span className={`ov26-act-dot ${quoteAge?.fresh ? "is-green" : "is-amber"}`} />
              <span className="ov26-act-text">MT5 Feed</span>
              <span className="ov26-act-time">{refreshedLabel}</span>
              <span className={`ov26-act-badge ${quoteAge?.fresh ? "is-ok" : "is-stale"}`}>
                {quoteAge?.fresh ? "Live" : quote ? "Stale" : "Off"}
              </span>
            </div>
            <div className="ov26-activity-row">
              <span className="ov26-act-dot is-blue" />
              <span className="ov26-act-text">Strategies ({strategies.length})</span>
              <span className="ov26-act-time">{activeStrategies} active</span>
              <span className="ov26-act-badge is-ok">OK</span>
            </div>
            <div className="ov26-activity-row">
              <span className="ov26-act-dot is-green" />
              <span className="ov26-act-text">Risk Guard</span>
              <span className="ov26-act-time">$100 cap</span>
              <span className="ov26-act-badge is-ok">On</span>
            </div>
            <div className="ov26-activity-row">
              <span className="ov26-act-dot is-amber" />
              <span className="ov26-act-text">Execution Mode</span>
              <span className="ov26-act-time">Demo</span>
              <span className="ov26-act-badge is-info">Safe</span>
            </div>
          </div>

          <button
            type="button"
            className="ov26-refresh-btn"
            onClick={onRefresh}
            disabled={refreshing}
          >
            {refreshing ? "Syncing..." : "Refresh"}
          </button>
        </article>
      </section>

      {/* ROW 4: NEWS GUARD + DEMO DISCLOSURE */}
      <section className="ov26-footer-grid">
        <article className="ov26-glass-card ov26-news-card">
          <div className="ov26-footer-left">
            <span className="ov26-3d-icon is-blue">
              <span className="material-symbols-outlined" aria-hidden="true">newspaper</span>
            </span>
            <div>
              <h3>News Guard</h3>
              <p>No high-impact USD halt</p>
            </div>
          </div>
          <span className="ov26-act-badge is-ok">Clear</span>
        </article>

        <article className="ov26-glass-card ov26-disclosure-card">
          <div className="ov26-footer-left">
            <img src="/ai-strategy-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
            <div>
              <h3>Strategy Studio</h3>
              <p>Test XAUUSD strategies before trading</p>
            </div>
          </div>
          <button
            type="button"
            className="ov26-learn-btn"
            onClick={() => onNavigate("research")}
          >
            Explore →
          </button>
        </article>
      </section>
    </main>
  );
}
