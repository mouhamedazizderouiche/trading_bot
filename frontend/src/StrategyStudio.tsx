import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

export type StrategyRules = {
  entries: string[];
  exits: string[];
  risk_and_sizing: string[];
  filters: string[];
};

export type EquityPoint = {
  timestamp: string;
  equity: number;
  drawdown_pct: number;
};

export type BacktestMetrics = {
  initial_equity: number;
  final_equity: number;
  realized_pnl: number;
  net_return_pct: number;
  win_rate_pct: number;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  profit_factor: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  avg_r_multiple: number;
  start_timestamp: string;
  end_timestamp: string;
};

export type BacktestTrade = {
  entry_time: string;
  exit_time: string;
  side: "BUY" | "SELL";
  entry_price: number;
  exit_price: number;
  stop_loss: number;
  take_profit: number;
  size_oz: number;
  gross_pnl: number;
  fees: number;
  net_pnl: number;
  r_multiple: number;
  exit_reason: string;
};

export type BacktestSignal = {
  timestamp: string;
  action: "BUY" | "SELL";
  price: number;
  reason: string;
};

export type BacktestResult = {
  instrument: string;
  timeframe: string;
  source: string;
  data_mode: "database" | "benchmark_sample";
  candles_evaluated: number;
  configuration: Record<string, unknown>;
  rules: StrategyRules;
  metrics: BacktestMetrics;
  equity_curve: EquityPoint[];
  signals: BacktestSignal[];
  trades: BacktestTrade[];
};

export type DiscoveryItem = {
  slug: string;
  name: string;
  creator: string;
  instrument: string;
  timeframe: string;
  category: string;
  version: number;
  description: string;
  configuration: Record<string, unknown>;
  rules: StrategyRules;
  benchmark_metrics: BacktestMetrics;
  benchmark_equity_curve: EquityPoint[];
  data_mode: string;
};

type ParsedStrategy = {
  name: string;
  instrument: string;
  timeframe: string;
  category: string;
  description: string;
  configuration: Record<string, unknown>;
  rules: StrategyRules;
  assumptions: string[];
};

type Props = {
  mode: "discovery" | "builder";
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
  onSavedToVault: (strategyId: number) => Promise<void>;
  onSwitchToBuilder: () => void;
  draftTemplate: {
    name: string;
    description: string;
    timeframe: string;
    configuration: Record<string, unknown>;
    rules: StrategyRules;
  } | null;
  onSelectTemplate: (template: {
    name: string;
    description: string;
    timeframe: string;
    configuration: Record<string, unknown>;
    rules: StrategyRules;
  }) => void;
};

const TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];
const CATEGORIES = ["All", "Reversal", "Trend"];

const STRATEGY_TEMPLATES: Array<{
  type: string;
  label: string;
  tag: string;
  timeframe: string;
  description: string;
  configuration: Record<string, unknown>;
}> = [
  {
    type: "gold_volume_profile",
    label: "Gold Volume Profile",
    tag: "Reversal · H4",
    timeframe: "H4",
    description: "VAL/POC/VAH sweep reversal with RSI & ATR stop.",
    configuration: {
      type: "gold_volume_profile",
      lookback_bars: 42,
      price_bins: 24,
      value_area_pct: 0.7,
      rsi_period: 14,
      rsi_oversold_max: 48,
      rsi_overbought_min: 52,
      atr_period: 14,
      atr_stop_mult: 1.4,
      risk_reward: 2.2,
    },
  },
  {
    type: "engulfing_trap",
    label: "Engulfing Trap",
    tag: "Reversal · M5",
    timeframe: "M5",
    description: "Liquidity sweep + engulfing reversal on volume.",
    configuration: {
      type: "engulfing_trap",
      swing_lookback: 12,
      volume_lookback: 10,
      volume_mult: 1.05,
      atr_period: 14,
      min_body_atr_ratio: 0.35,
      atr_stop_mult: 1.3,
      risk_reward: 2.1,
    },
  },
  {
    type: "ema_rsi_atr",
    label: "EMA + RSI + ATR",
    tag: "Trend · H1",
    timeframe: "H1",
    description: "EMA crossover filtered by RSI(14) & ATR stop.",
    configuration: {
      type: "ema_rsi_atr",
      fast_ema: 20,
      slow_ema: 50,
      rsi_period: 14,
      rsi_long_min: 52,
      rsi_short_max: 48,
      atr_period: 14,
      atr_stop_mult: 1.5,
      risk_reward: 2.0,
    },
  },
  {
    type: "supertrend_momentum",
    label: "SuperTrend",
    tag: "Trend · M15",
    timeframe: "M15",
    description: "SuperTrend flips aligned with trend EMA.",
    configuration: {
      type: "supertrend_momentum",
      atr_period: 10,
      atr_multiplier: 2.8,
      trend_ema_period: 80,
      risk_reward: 2.2,
    },
  },
  {
    type: "moving_average_crossover",
    label: "SMA Crossover",
    tag: "Trend · M5",
    timeframe: "M5",
    description: "Fast/slow simple moving average crossover.",
    configuration: {
      type: "moving_average_crossover",
      fast_period: 10,
      slow_period: 30,
    },
  },
];

const PROMPT_PRESETS = [
  {
    label: "Gold Volume Profile (H4)",
    prompt: "Gold Volume Profile reversal on H4 with 48 bar lookback, 1.4x ATR stop and 2.2R target",
  },
  {
    label: "Engulfing Trap (M5)",
    prompt: "Engulfing Trap on M5 with 12 bar swing low sweep and 1.1x volume confirmation",
  },
  {
    label: "EMA 20/50 + RSI (H1)",
    prompt: "EMA 20/50 crossover with RSI 14 and 1.5x ATR stop on H1",
  },
  {
    label: "SuperTrend (M15)",
    prompt: "SuperTrend ATR(10) 2.8x multiplier with EMA 80 trend filter on M15",
  },
];

function cardThumbForSlug(slug: string): string {
  if (slug.includes("volume-profile")) return "/gold-bars-3d.jpg";
  if (slug.includes("engulfing")) return "/market-terminal-3d.jpg";
  if (slug.includes("supertrend")) return "/auto-bot-core-3d.jpg";
  if (slug.includes("ema-rsi")) return "/ai-strategy-3d.jpg";
  return "/risk-shield-3d.jpg";
}

function shortDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatMoney(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}$${value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function EquitySparkline({
  points,
  height = 84,
  interactive = false,
}: {
  points: EquityPoint[];
  height?: number;
  interactive?: boolean;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  if (!points || points.length < 2) {
    return <div className="cs-sparkline-empty">No curve data</div>;
  }

  const width = 320;
  const pad = 6;
  const values = points.map((p) => p.equity);
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const range = maxVal - minVal || 1;

  const coords = points.map((p, idx) => {
    const x = pad + (idx / (points.length - 1)) * (width - pad * 2);
    const y = height - pad - ((p.equity - minVal) / range) * (height - pad * 2);
    return { x, y };
  });

  const linePath = coords
    .map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
    .join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${height - pad} L${coords[0].x.toFixed(1)},${height - pad} Z`;

  const isPositive = values[values.length - 1] >= values[0];
  const stroke = isPositive ? "#34d399" : "#f87171";
  const fill = isPositive ? "rgba(52, 211, 153, 0.16)" : "rgba(248, 113, 113, 0.16)";
  const activePoint = hoverIdx !== null ? points[hoverIdx] : null;
  const activeCoord = hoverIdx !== null ? coords[hoverIdx] : null;

  return (
    <div className="cs-chart-wrap">
      {interactive && activePoint && (
        <div className="cs-chart-tooltip">
          <span>{shortDate(activePoint.timestamp)}</span>
          <strong>
            ${activePoint.equity.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </strong>
          <span className="is-neg">-{activePoint.drawdown_pct.toFixed(1)}%</span>
        </div>
      )}
      <svg
        className="cs-sparkline"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="Equity curve sparkline"
        onMouseMove={(event) => {
          if (!interactive) return;
          const rect = event.currentTarget.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / (rect.width || 1)));
          setHoverIdx(Math.round(ratio * (points.length - 1)));
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <path d={areaPath} fill={fill} />
        <path d={linePath} fill="none" stroke={stroke} strokeWidth="2.1" strokeLinejoin="round" />
        {interactive && activeCoord && (
          <>
            <line
              x1={activeCoord.x}
              y1={pad}
              x2={activeCoord.x}
              y2={height - pad}
              stroke="rgba(245, 198, 92, 0.55)"
              strokeDasharray="3 3"
              strokeWidth="1"
            />
            <circle cx={activeCoord.x} cy={activeCoord.y} r="3.6" fill="#f5c65c" stroke="#070b11" strokeWidth="1.5" />
          </>
        )}
      </svg>
    </div>
  );
}

function RulesBreakdown({ rules }: { rules: StrategyRules }) {
  const sections: Array<{ label: string; tone: string; items: string[] }> = [
    { label: "Entries", tone: "is-pos", items: rules.entries },
    { label: "Exits", tone: "is-gold", items: rules.exits },
    { label: "Risk & Sizing", tone: "is-blue", items: rules.risk_and_sizing },
    { label: "Filters", tone: "is-muted", items: rules.filters },
  ];

  return (
    <div className="cs-rules-grid">
      {sections.map((section) => (
        <div key={section.label} className="cs-rule-block">
          <span className="cs-rule-title">{section.label}</span>
          <ul>
            {section.items.map((line, idx) => (
              <li key={idx}>{line}</li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

export default function StrategyStudio({
  mode,
  authenticatedFetch,
  onSavedToVault,
  onSwitchToBuilder,
  draftTemplate,
  onSelectTemplate,
}: Props) {
  const [catalog, setCatalog] = useState<DiscoveryItem[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("All");
  const [timeframeFilter, setTimeframeFilter] = useState("All");
  const [cardViewMode, setCardViewMode] = useState<Record<string, "results" | "rules">>({});

  const [prompt, setPrompt] = useState(PROMPT_PRESETS[0].prompt);
  const [builderName, setBuilderName] = useState("Gold Volume Profile (H4)");
  const [builderDescription, setBuilderDescription] = useState(
    "Rolling Volume Profile (VAL/POC/VAH) liquidity sweep reversal with RSI filter & ATR stop.",
  );
  const [builderTimeframe, setBuilderTimeframe] = useState("H4");
  const [builderConfig, setBuilderConfig] = useState<Record<string, unknown>>({
    type: "gold_volume_profile",
    lookback_bars: 42,
    price_bins: 24,
    value_area_pct: 0.7,
    rsi_period: 14,
    rsi_oversold_max: 48,
    rsi_overbought_min: 52,
    atr_period: 14,
    atr_stop_mult: 1.4,
    risk_reward: 2.2,
  });
  const [builderRules, setBuilderRules] = useState<StrategyRules | null>(null);
  const [assumptions, setAssumptions] = useState<string[]>([]);

  const [initialEquity, setInitialEquity] = useState("10000");
  const [riskPct, setRiskPct] = useState("1.0");
  const [spreadDollars, setSpreadDollars] = useState("0.25");
  const [slippageDollars, setSlippageDollars] = useState("0.05");
  const [dataSource, setDataSource] = useState("mt5");
  const [backtestResult, setBacktestResult] = useState<BacktestResult | null>(null);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [copiedJson, setCopiedJson] = useState(false);
  const [studioError, setStudioError] = useState("");
  const [studioNotice, setStudioNotice] = useState("");

  const discoveryRequestedRef = useRef(false);

  const loadDiscovery = useCallback(async () => {
    setCatalogLoading(true);
    setCatalogError("");
    try {
      const response = await authenticatedFetch("/api/v1/strategies/discovery");
      if (!response.ok) {
        throw new Error(`Failed to load Discovery catalog (HTTP ${response.status}).`);
      }
      const data = (await response.json()) as DiscoveryItem[];
      setCatalog(Array.isArray(data) ? data : []);
    } catch (err) {
      discoveryRequestedRef.current = false;
      setCatalogError(err instanceof Error ? err.message : "Could not load Discovery strategies.");
    } finally {
      setCatalogLoading(false);
    }
  }, [authenticatedFetch]);

  useEffect(() => {
    if (mode === "discovery" && !discoveryRequestedRef.current) {
      discoveryRequestedRef.current = true;
      void loadDiscovery();
    }
  }, [mode, loadDiscovery]);

  useEffect(() => {
    if (!draftTemplate) return;
    setBuilderName(draftTemplate.name);
    setBuilderDescription(draftTemplate.description);
    setBuilderTimeframe(draftTemplate.timeframe);
    setBuilderConfig({ ...draftTemplate.configuration });
    setBuilderRules(draftTemplate.rules);
    setBacktestResult(null);
    setStudioError("");
    setStudioNotice(`Loaded "${draftTemplate.name}" — ready to backtest.`);
  }, [draftTemplate]);

  const filteredCatalog = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return catalog.filter((item) => {
      if (categoryFilter !== "All" && item.category.toLowerCase() !== categoryFilter.toLowerCase()) {
        return false;
      }
      if (timeframeFilter !== "All" && item.timeframe.toUpperCase() !== timeframeFilter.toUpperCase()) {
        return false;
      }
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        item.timeframe.toLowerCase().includes(q)
      );
    });
  }, [catalog, searchQuery, categoryFilter, timeframeFilter]);

  async function handleParsePrompt(event?: FormEvent) {
    event?.preventDefault();
    if (!prompt.trim()) return;
    setBusyAction("parse");
    setStudioError("");
    setStudioNotice("");
    try {
      const response = await authenticatedFetch("/api/v1/strategies/studio/parse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: prompt.trim() }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Parse failed (HTTP ${response.status}).`);
      }
      const parsed = (await response.json()) as ParsedStrategy;
      setBuilderName(parsed.name);
      setBuilderDescription(parsed.description);
      setBuilderTimeframe(parsed.timeframe);
      setBuilderConfig(parsed.configuration);
      setBuilderRules(parsed.rules);
      setAssumptions(parsed.assumptions || []);
      setBacktestResult(null);
      setStudioNotice(`Rules ready for "${parsed.name}".`);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : "Could not parse prompt.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRunBacktest() {
    setBusyAction("backtest");
    setStudioError("");
    setStudioNotice("");
    try {
      const response = await authenticatedFetch("/api/v1/strategies/studio/backtest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instrument: "XAUUSD",
          timeframe: builderTimeframe,
          source: dataSource.trim() || "mt5",
          configuration: builderConfig,
          initial_equity: Number(initialEquity) || 10000,
          risk_per_trade_pct: Number(riskPct) || 1.0,
          spread_dollars: Number(spreadDollars) || 0.25,
          slippage_dollars: Number(slippageDollars) || 0.05,
          use_benchmark_fallback: true,
        }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Backtest failed (HTTP ${response.status}).`);
      }
      const result = (await response.json()) as BacktestResult;
      setBacktestResult(result);
      setBuilderRules(result.rules);
      setStudioNotice(
        result.data_mode === "database"
          ? `Tested on ${result.candles_evaluated} local MT5 candles.`
          : `Tested on ${result.candles_evaluated} XAUUSD benchmark candles.`,
      );
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : "Backtest failed.");
    } finally {
      setBusyAction(null);
    }
  }

  async function saveStrategyToVault(
    name: string,
    description: string,
    timeframe: string,
    configuration: Record<string, unknown>,
  ) {
    setBusyAction("save");
    setStudioError("");
    setStudioNotice("");
    try {
      const createRes = await authenticatedFetch("/api/v1/strategies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim().slice(0, 100),
          description: description.trim() || null,
        }),
      });
      if (!createRes.ok) {
        const body = await createRes.json().catch(() => ({}));
        throw new Error(body.detail || `Could not create strategy (HTTP ${createRes.status}).`);
      }
      const created = (await createRes.json()) as { id: number };

      const versionRes = await authenticatedFetch(`/api/v1/strategies/${created.id}/versions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instrument: "XAUUSD",
          timeframe,
          configuration,
        }),
      });
      if (!versionRes.ok) {
        const body = await versionRes.json().catch(() => ({}));
        throw new Error(body.detail || `Could not create version (HTTP ${versionRes.status}).`);
      }

      setStudioNotice(`Saved "${name}" (v1) to Vault.`);
      await onSavedToVault(created.id);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : "Could not save strategy.");
    } finally {
      setBusyAction(null);
    }
  }

  function updateConfigParam(key: string, rawValue: string, isInteger: boolean) {
    const num = Number(rawValue);
    if (!Number.isFinite(num)) return;
    setBuilderConfig((prev) => ({
      ...prev,
      [key]: isInteger ? Math.round(num) : num,
    }));
  }

  if (mode === "discovery") {
    return (
      <div className="cs-discovery studio26-discovery">
        <div className="cs-discovery-toolbar studio26-toolbar">
          <div className="cs-search-wrap">
            <input
              type="search"
              className="cs-search-input"
              placeholder="Search XAUUSD strategies..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              aria-label="Search Discovery strategies"
            />
          </div>

          <div className="cs-filter-group">
            {CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                className={`cs-filter-pill ${categoryFilter === cat ? "is-active" : ""}`}
                onClick={() => setCategoryFilter(cat)}
              >
                {cat}
              </button>
            ))}

            <select
              className="cs-filter-select"
              value={timeframeFilter}
              onChange={(e) => setTimeframeFilter(e.target.value)}
              aria-label="Filter by timeframe"
            >
              <option value="All">All TFs</option>
              {TIMEFRAMES.map((tf) => (
                <option key={tf} value={tf}>{tf}</option>
              ))}
            </select>

            <span className="ov26-muted-xs">{filteredCatalog.length} models</span>
          </div>
        </div>

        {catalogError && <div className="error-message" role="alert">{catalogError}</div>}
        {studioError && <div className="error-message" role="alert">{studioError}</div>}
        {studioNotice && <div className="success-message" role="status">{studioNotice}</div>}

        {catalogLoading ? (
          <p className="panel-message">Loading XAUUSD strategies...</p>
        ) : filteredCatalog.length === 0 ? (
          <p className="panel-message">No strategies match your filter.</p>
        ) : (
          <div className="cs-discovery-grid">
            {filteredCatalog.map((item) => {
              const view = cardViewMode[item.slug] ?? "results";
              const m = item.benchmark_metrics;
              return (
                <article key={item.slug} className="cs-card studio26-card">
                  <div className="cs-card-header">
                    <div className="studio26-card-id">
                      <img
                        src={cardThumbForSlug(item.slug)}
                        alt=""
                        className="studio26-card-3d"
                        aria-hidden="true"
                      />
                      <div>
                        <div className="cs-card-title-row">
                          <h3>{item.name}</h3>
                          <span className="cs-badge-tag">
                            {item.instrument} · {item.timeframe}
                          </span>
                        </div>
                        <span className="cs-card-meta">
                          {item.category} · v{item.version} · Backtested
                        </span>
                      </div>
                    </div>

                    <div className="cs-card-toggle">
                      <button
                        type="button"
                        className={view === "results" ? "is-active" : ""}
                        onClick={() =>
                          setCardViewMode((prev) => ({ ...prev, [item.slug]: "results" }))
                        }
                      >
                        Results
                      </button>
                      <button
                        type="button"
                        className={view === "rules" ? "is-active" : ""}
                        onClick={() =>
                          setCardViewMode((prev) => ({ ...prev, [item.slug]: "rules" }))
                        }
                      >
                        Rules
                      </button>
                    </div>
                  </div>

                  {view === "results" ? (
                    <div className="cs-card-results">
                      <div className="cs-metric-row">
                        <div>
                          <span className="cs-metric-label">Profit</span>
                          <strong className={m.realized_pnl >= 0 ? "is-pos" : "is-neg"}>
                            {formatMoney(m.realized_pnl)}
                          </strong>
                        </div>
                        <div>
                          <span className="cs-metric-label">Win Rate</span>
                          <strong>{m.win_rate_pct.toFixed(1)}%</strong>
                        </div>
                        <div>
                          <span className="cs-metric-label">PF</span>
                          <strong>{m.profit_factor.toFixed(2)}</strong>
                        </div>
                        <div>
                          <span className="cs-metric-label">Trades</span>
                          <strong>{m.total_trades}</strong>
                        </div>
                      </div>

                      <EquitySparkline points={item.benchmark_equity_curve} interactive />

                      <div className="cs-wl-bar" title={`Win rate ${m.win_rate_pct.toFixed(1)}%`}>
                        <div
                          className="cs-wl-bar-win"
                          style={{ width: `${Math.min(100, Math.max(0, m.win_rate_pct))}%` }}
                        />
                      </div>

                      <div className="cs-sparkline-dates">
                        <span>{shortDate(m.start_timestamp)}</span>
                        <span className="cs-sample-pill">Max DD -{m.max_drawdown_pct.toFixed(1)}%</span>
                        <span>{shortDate(m.end_timestamp)}</span>
                      </div>
                    </div>
                  ) : (
                    <RulesBreakdown rules={item.rules} />
                  )}

                  <p className="cs-card-desc">{item.description}</p>

                  <div className="cs-card-footer">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busyAction !== null}
                      onClick={() => {
                        onSelectTemplate({
                          name: item.name,
                          description: item.description,
                          timeframe: item.timeframe,
                          configuration: item.configuration,
                          rules: item.rules,
                        });
                        onSwitchToBuilder();
                      }}
                    >
                      Test in Builder
                    </button>
                    <button
                      type="button"
                      className="login-button"
                      disabled={busyAction !== null}
                      onClick={() =>
                        void saveStrategyToVault(
                          item.name,
                          item.description,
                          item.timeframe,
                          item.configuration,
                        )
                      }
                    >
                      {busyAction === "save" ? "Cloning..." : "Clone to Vault"}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  // BUILD & BACKTEST LAB
  const numericEntries = Object.entries(builderConfig).filter(
    ([key, val]) => key !== "type" && typeof val === "number",
  ) as Array<[string, number]>;

  return (
    <div className="cs-builder studio26-builder">
      {studioError && <div className="error-message" role="alert">{studioError}</div>}
      {studioNotice && <div className="success-message" role="status">{studioNotice}</div>}

      <form className="cs-prompt-panel studio26-prompt" onSubmit={handleParsePrompt}>
        <div className="studio26-prompt-head">
          <img src="/ai-strategy-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
          <div>
            <span className="eyebrow">1. PICK A STRATEGY TYPE OR DESCRIBE YOUR IDEA</span>
            <h3>Create New XAUUSD Strategy</h3>
          </div>
        </div>

        <div className="studio26-type-grid" role="group" aria-label="Strategy type templates">
          {STRATEGY_TEMPLATES.map((tpl) => {
            const isSelected = builderConfig.type === tpl.type;
            return (
              <button
                key={tpl.type}
                type="button"
                className={`studio26-type-btn ${isSelected ? "is-active" : ""}`}
                onClick={() => {
                  setBuilderName(`My ${tpl.label} (${tpl.timeframe})`);
                  setBuilderDescription(tpl.description);
                  setBuilderTimeframe(tpl.timeframe);
                  setBuilderConfig({ ...tpl.configuration });
                  setBuilderRules(null);
                  setBacktestResult(null);
                  setStudioNotice(`Selected ${tpl.label} template — customize below or run backtest.`);
                }}
              >
                <strong>{tpl.label}</strong>
                <span>{tpl.tag}</span>
              </button>
            );
          })}
        </div>

        <textarea
          className="cs-prompt-input"
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Or type your own idea: e.g. Engulfing trap on M15 with 14 bar swing and 2.5R target"
          disabled={busyAction !== null}
        />

        <div className="studio26-prompt-foot">
          <div className="cs-example-chips">
            {PROMPT_PRESETS.map((ex) => (
              <button
                key={ex.label}
                type="button"
                className="cs-chip"
                onClick={() => setPrompt(ex.prompt)}
                disabled={busyAction !== null}
              >
                {ex.label}
              </button>
            ))}
          </div>

          <button
            type="submit"
            className="login-button"
            disabled={busyAction !== null || !prompt.trim()}
          >
            {busyAction === "parse" ? "Extracting..." : "Extract Structured Rules"}
          </button>
        </div>
      </form>

      <div className="cs-builder-grid">
        <section className="cs-panel">
          <div className="cs-panel-head">
            <div>
              <span className="eyebrow">2. PARAMETERS</span>
              <h3>{builderName}</h3>
            </div>
            <span className="cs-badge-tag">
              {String(builderConfig.type || "custom")} · {builderTimeframe}
            </span>
          </div>

          <div className="cs-param-grid">
            <label>
              Name
              <input
                value={builderName}
                onChange={(e) => setBuilderName(e.target.value)}
                maxLength={100}
              />
            </label>
            <label>
              Timeframe
              <select
                value={builderTimeframe}
                onChange={(e) => setBuilderTimeframe(e.target.value)}
              >
                {TIMEFRAMES.map((tf) => (
                  <option key={tf} value={tf}>{tf}</option>
                ))}
              </select>
            </label>
            <label style={{ gridColumn: "1 / -1" }}>
              Notes / Description
              <input
                value={builderDescription}
                onChange={(e) => setBuilderDescription(e.target.value)}
                maxLength={300}
                placeholder="Short note about this strategy..."
              />
            </label>
            {numericEntries.map(([key, val]) => {
              const isInt =
                Number.isInteger(val) &&
                !key.includes("pct") &&
                !key.includes("mult") &&
                !key.includes("ratio") &&
                !key.includes("reward") &&
                !key.includes("min") &&
                !key.includes("max");
              return (
                <label key={key}>
                  {key.replace(/_/g, " ")}
                  <input
                    type="number"
                    step={isInt ? "1" : "0.05"}
                    value={String(val)}
                    onChange={(e) => updateConfigParam(key, e.target.value, isInt)}
                  />
                </label>
              );
            })}
          </div>

          {assumptions.length > 0 && (
            <div className="cs-assumptions">
              <span className="cs-rule-title">Notes</span>
              <ul>
                {assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          )}

          {builderRules && <RulesBreakdown rules={builderRules} />}
        </section>

        <section className="cs-panel">
          <div className="cs-panel-head">
            <div>
              <span className="eyebrow">3. BACKTEST LAB</span>
              <h3>Replay &amp; Metrics</h3>
            </div>
            <img src="/market-terminal-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
          </div>

          <div className="cs-param-grid">
            <label>
              Equity ($)
              <input
                type="number"
                min="500"
                step="500"
                value={initialEquity}
                onChange={(e) => setInitialEquity(e.target.value)}
              />
            </label>
            <label>
              Risk / Trade (%)
              <input
                type="number"
                min="0.1"
                max="10"
                step="0.1"
                value={riskPct}
                onChange={(e) => setRiskPct(e.target.value)}
              />
            </label>
            <label>
              Spread ($)
              <input
                type="number"
                min="0"
                max="5"
                step="0.05"
                value={spreadDollars}
                onChange={(e) => setSpreadDollars(e.target.value)}
              />
            </label>
            <label>
              Slippage ($)
              <input
                type="number"
                min="0"
                max="5"
                step="0.01"
                value={slippageDollars}
                onChange={(e) => setSlippageDollars(e.target.value)}
              />
            </label>
            <label>
              Source
              <input
                value={dataSource}
                onChange={(e) => setDataSource(e.target.value)}
                placeholder="mt5"
              />
            </label>
          </div>

          <div className="cs-builder-actions">
            <button
              type="button"
              className="login-button"
              disabled={busyAction !== null}
              onClick={() => void handleRunBacktest()}
            >
              {busyAction === "backtest" ? "Running..." : "Run Deterministic Backtest"}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={busyAction !== null}
              onClick={() =>
                void saveStrategyToVault(
                  builderName,
                  builderDescription,
                  builderTimeframe,
                  builderConfig,
                )
              }
            >
              {busyAction === "save" ? "Saving..." : "Save to Vault"}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                void navigator.clipboard?.writeText(JSON.stringify(builderConfig, null, 2));
                setCopiedJson(true);
                window.setTimeout(() => setCopiedJson(false), 1800);
              }}
            >
              {copiedJson ? "Copied!" : "Copy JSON"}
            </button>
          </div>

          {backtestResult && (
            <div className="cs-bt-results">
              <div className="cs-bt-banner">
                <span>
                  {backtestResult.instrument} · {backtestResult.timeframe} · {backtestResult.candles_evaluated} bars
                </span>
                <span className="cs-sample-pill">
                  {backtestResult.data_mode === "database"
                    ? `Local DB (${backtestResult.source})`
                    : "XAUUSD Benchmark Sample"}
                </span>
              </div>

              <div className="cs-kpi-grid">
                <div className="cs-kpi">
                  <span>Profit</span>
                  <strong className={backtestResult.metrics.realized_pnl >= 0 ? "is-pos" : "is-neg"}>
                    {formatMoney(backtestResult.metrics.realized_pnl)}
                  </strong>
                </div>
                <div className="cs-kpi">
                  <span>Return</span>
                  <strong className={backtestResult.metrics.net_return_pct >= 0 ? "is-pos" : "is-neg"}>
                    {backtestResult.metrics.net_return_pct >= 0 ? "+" : ""}
                    {backtestResult.metrics.net_return_pct.toFixed(2)}%
                  </strong>
                </div>
                <div className="cs-kpi">
                  <span>Win Rate</span>
                  <strong>{backtestResult.metrics.win_rate_pct.toFixed(1)}%</strong>
                </div>
                <div className="cs-kpi">
                  <span>PF</span>
                  <strong>{backtestResult.metrics.profit_factor.toFixed(2)}</strong>
                </div>
                <div className="cs-kpi">
                  <span>Max DD</span>
                  <strong className="is-neg">-{backtestResult.metrics.max_drawdown_pct.toFixed(2)}%</strong>
                </div>
                <div className="cs-kpi">
                  <span>Trades / Sharpe</span>
                  <strong>
                    {backtestResult.metrics.total_trades} / {backtestResult.metrics.sharpe_ratio.toFixed(2)}
                  </strong>
                </div>
              </div>

              <EquitySparkline points={backtestResult.equity_curve} height={116} interactive />

              {backtestResult.trades.length > 0 && (
                <div className="cs-trades-wrap">
                  <h4>Recent Trades ({backtestResult.trades.length})</h4>
                  <div className="cs-trades-table-scroll">
                    <table className="cs-trades-table">
                      <thead>
                        <tr>
                          <th>Side</th>
                          <th>Entry</th>
                          <th>Exit</th>
                          <th>Size</th>
                          <th>Net P&amp;L</th>
                          <th>R</th>
                          <th>Exit</th>
                        </tr>
                      </thead>
                      <tbody>
                        {backtestResult.trades.slice(-15).reverse().map((t, idx) => (
                          <tr key={idx}>
                            <td className={t.side === "BUY" ? "is-pos" : "is-neg"}>{t.side}</td>
                            <td>{t.entry_price.toFixed(2)}</td>
                            <td>{t.exit_price.toFixed(2)}</td>
                            <td>{t.size_oz.toFixed(2)}</td>
                            <td className={t.net_pnl >= 0 ? "is-pos" : "is-neg"}>
                              {formatMoney(t.net_pnl)}
                            </td>
                            <td>{t.r_multiple.toFixed(2)}R</td>
                            <td>{t.exit_reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
