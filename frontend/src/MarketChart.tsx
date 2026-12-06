import { useEffect, useMemo, useState } from "react";

type CandleSource = {
  source: string;
  candle_count: number;
  latest_candle_at: string | null;
};

type Candle = {
  id: number;
  instrument: string;
  timeframe: string;
  timestamp: string;
  open: string | number;
  high: string | number;
  low: string | number;
  close: string | number;
  volume: string | number;
  source: string;
  is_complete: boolean;
};

type Props = {
  authenticatedFetch: (
    url: string,
    init?: RequestInit,
  ) => Promise<Response>;
  accountsCount?: number;
  refreshTrigger?: number;
  onTimeframeChange?: (label: string) => void;
};

const TIMEFRAMES = [
  { label: "M1", value: "1m" },
  { label: "M5", value: "5m" },
  { label: "M15", value: "15m" },
  { label: "M30", value: "30m" },
  { label: "H1", value: "1h" },
  { label: "H4", value: "4h" },
  { label: "D1", value: "1d" },
];

const CHART_WIDTH = 880;
const CHART_HEIGHT = 340;
const PLOT_RIGHT = 810;
const BASELINE_Y = 312;
const CHART_PADDING = {
  top: 20,
  right: 70,
  bottom: 28,
  left: 10,
};

function finiteNumber(value: unknown): number | null {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function isCandle(value: unknown, timeframe: string, source: string): value is Candle {
  if (!value || typeof value !== "object") return false;

  const candle = value as Record<string, unknown>;
  const open = finiteNumber(candle.open);
  const high = finiteNumber(candle.high);
  const low = finiteNumber(candle.low);
  const close = finiteNumber(candle.close);
  const volume = finiteNumber(candle.volume);

  return (
    typeof candle.id === "number" &&
    Number.isInteger(candle.id) &&
    candle.instrument === "XAUUSD" &&
    candle.timeframe === timeframe &&
    candle.source === source &&
    typeof candle.timestamp === "string" &&
    Number.isFinite(Date.parse(candle.timestamp)) &&
    typeof candle.source === "string" &&
    candle.source.length > 0 &&
    candle.is_complete === true &&
    open !== null &&
    high !== null &&
    low !== null &&
    close !== null &&
    volume !== null &&
    open > 0 &&
    high > 0 &&
    low > 0 &&
    close > 0 &&
    volume >= 0 &&
    high >= Math.max(open, close, low) &&
    low <= Math.min(open, close, high)
  );
}

function formatPrice(value: number): string {
  return value.toFixed(2);
}

function formatTime(value: string): string {
  const date = new Date(value);

  return `${date.toLocaleString("en-US", {
    timeZone: "UTC",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  })} UTC`;
}

export default function MarketChart({
  authenticatedFetch,
  accountsCount = 0,
  refreshTrigger = 0,
  onTimeframeChange,
}: Props) {
  const [timeframe, setTimeframe] = useState("15m");
  const [sources, setSources] = useState<CandleSource[]>([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showSma, setShowSma] = useState(true);

  const timeframeLabel =
    TIMEFRAMES.find((item) => item.value === timeframe)?.label ?? timeframe.toUpperCase();

  useEffect(() => {
    onTimeframeChange?.(timeframeLabel);
  }, [timeframeLabel, onTimeframeChange]);

  useEffect(() => {
    let cancelled = false;

    async function loadChart() {
      setLoading(true);
      setError("");
      setCandles([]);

      try {
        const sourceParams = new URLSearchParams({
          instrument: "XAUUSD",
          timeframe,
          min_candles: "1",
        });

        const sourceResponse = await authenticatedFetch(
          `/api/v1/market-data/sources?${sourceParams.toString()}`,
        );

        if (!sourceResponse.ok) {
          throw new Error("Unable to load available candle sources.");
        }

        const sourceData: unknown = await sourceResponse.json();

        if (
          !Array.isArray(sourceData) ||
          !sourceData.every(
            (item) =>
              item !== null &&
              typeof item === "object" &&
              typeof item.source === "string" &&
              item.source.length > 0 &&
              typeof item.candle_count === "number" &&
              Number.isFinite(item.candle_count) &&
              (item.latest_candle_at === null ||
                typeof item.latest_candle_at === "string"),
          )
        ) {
          throw new Error("The candle source response was invalid.");
        }

        if (cancelled) return;

        const availableSources = sourceData as CandleSource[];
        setSources(availableSources);

        if (availableSources.length === 0) {
          setSelectedSource("");
          setCandles([]);
          return;
        }

        const preferredMt5 = availableSources.find(
          (item) => item.source.toLowerCase() === "mt5",
        );
        const source = availableSources.some(
          (item) => item.source === selectedSource,
        )
          ? selectedSource
          : (preferredMt5 ?? availableSources[0]).source;

        setSelectedSource(source);

        const candleParams = new URLSearchParams({
          instrument: "XAUUSD",
          timeframe,
          source,
          limit: "100",
        });

        const candleResponse = await authenticatedFetch(
          `/api/v1/market-data/candles/latest?${candleParams.toString()}`,
        );

        if (!candleResponse.ok) {
          throw new Error("Unable to load stored market candles.");
        }

        const candleData: unknown = await candleResponse.json();

        if (
          !Array.isArray(candleData) ||
          !candleData.every((item) => isCandle(item, timeframe, source))
        ) {
          throw new Error("The candle response was invalid.");
        }

        if (cancelled) return;

        const orderedCandles = [...(candleData as Candle[])].sort(
          (a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp),
        );

        setCandles(orderedCandles);
      } catch (cause) {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "Unable to load chart data.",
          );
          setSources([]);
          setCandles([]);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadChart();

    return () => {
      cancelled = true;
    };
  }, [authenticatedFetch, timeframe, refreshTrigger]);

  const chart = useMemo(() => {
    if (candles.length === 0) return null;

    const values = candles.flatMap((candle) => [
      Number(candle.high),
      Number(candle.low),
    ]);
    const volumes = candles.map((candle) => Number(candle.volume));
    const maxVolume = Math.max(...volumes, 1);

    const minimum = Math.min(...values);
    const maximum = Math.max(...values);
    const range = maximum - minimum || Math.max(maximum * 0.001, 0.01);
    const paddedMinimum = minimum - range * 0.08;
    const paddedMaximum = maximum + range * 0.08;

    const plotWidth = PLOT_RIGHT - CHART_PADDING.left;
    const priceHeight = BASELINE_Y - CHART_PADDING.top - 52;
    const slotWidth = plotWidth / candles.length;
    const bodyWidth = Math.max(2, Math.min(10, slotWidth * 0.62));

    const y = (price: number) =>
      CHART_PADDING.top +
      ((paddedMaximum - price) / (paddedMaximum - paddedMinimum)) * priceHeight;

    const items = candles.map((candle, index) => {
      const open = Number(candle.open);
      const close = Number(candle.close);
      const high = Number(candle.high);
      const low = Number(candle.low);
      const vol = Number(candle.volume);
      const centerX = CHART_PADDING.left + slotWidth * (index + 0.5);
      const bodyTop = Math.min(y(open), y(close));
      const bodyHeight = Math.max(1, Math.abs(y(open) - y(close)));
      const volHeight = Math.max(2, (vol / maxVolume) * 44);

      return {
        id: candle.id,
        x: centerX,
        wickTop: y(high),
        wickBottom: y(low),
        bodyX: centerX - bodyWidth / 2,
        bodyY: bodyTop,
        bodyWidth,
        bodyHeight,
        volHeight,
        bullish: close >= open,
      };
    });

    const smaCoords: string[] = [];
    const windowSize = Math.min(20, candles.length);
    if (windowSize >= 2) {
      let runningSum = 0;
      for (let i = 0; i < candles.length; i += 1) {
        runningSum += Number(candles[i].close);
        if (i >= windowSize) {
          runningSum -= Number(candles[i - windowSize].close);
        }
        if (i >= windowSize - 1) {
          const avg = runningSum / windowSize;
          smaCoords.push(`${items[i].x.toFixed(1)},${y(avg).toFixed(1)}`);
        }
      }
    }

    const ticks = Array.from({ length: 5 }, (_, index) => {
      const price =
        paddedMaximum - ((paddedMaximum - paddedMinimum) * index) / 4;
      return { price, y: y(price) };
    });

    const latestClose = Number(candles[candles.length - 1].close);
    const latestY = Math.max(
      CHART_PADDING.top + 8,
      Math.min(BASELINE_Y - 14, y(latestClose)),
    );

    return {
      items,
      ticks,
      smaPoints: smaCoords.join(" "),
      latestClose,
      latestY,
    };
  }, [candles]);

  const latestCandle = candles.length > 0 ? candles[candles.length - 1] : null;
  const activeSourceInfo = sources.find((s) => s.source === selectedSource);
  const totalStoredBars = activeSourceInfo?.candle_count ?? 0;
  const loadedRatioPct =
    totalStoredBars > 0
      ? Math.min(100, Math.round((candles.length / totalStoredBars) * 100))
      : 0;

  return (
    <article className="ov-panel ov-chart-panel" aria-label="XAUUSD candlestick chart">
      {/* Chart Header */}
      <header className="ov-chart-header">
        <div className="ov-chart-title-group">
          <div className="ov-title-row">
            <h2 className="ov-panel-title">XAUUSD · {timeframeLabel} Price Structure</h2>
            <span className="ov-badge-muted">STORED DATA</span>
          </div>
          <p className="ov-mono-xs ov-text-secondary">
            {latestCandle
              ? `O: ${formatPrice(Number(latestCandle.open))} · H: ${formatPrice(Number(latestCandle.high))} · L: ${formatPrice(Number(latestCandle.low))} · C: ${formatPrice(Number(latestCandle.close))}`
              : "O: — · H: — · L: — · C: — · Read-only completed candles"}
          </p>
        </div>

        <div className="ov-chart-controls">
          <div role="tablist" aria-label="Chart Timeframe" className="ov-tf-group">
            {TIMEFRAMES.map((item) => {
              const selected = timeframe === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-pressed={selected}
                  className={selected ? "ov-tf-btn active" : "ov-tf-btn"}
                  onClick={() => setTimeframe(item.value)}
                  disabled={loading}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            aria-pressed={showSma}
            onClick={() => setShowSma((v) => !v)}
            className={`ov-sma-btn ${showSma ? "active" : ""}`}
          >
            <span className="ov-sma-swatch" />
            <span>SMA</span>
          </button>

          <button
            type="button"
            aria-label="Chart display settings"
            className="ov-icon-btn"
          >
            <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">
              tune
            </span>
          </button>
        </div>
      </header>

      {/* Chart Body: SVG Left + 3 Stacked Parameter Cards Right */}
      <div className="ov-chart-body">
        <div className="ov-chart-canvas">
          <div className="ov-chart-legend-bar">
            <span className="ov-badge-surface">
              {selectedSource ? `SOURCE: ${selectedSource.toUpperCase()}` : "READ-ONLY"}
            </span>
            <div className="ov-chart-legend-items">
              {showSma && chart?.smaPoints && (
                <span className="ov-legend-item ov-text-gold">
                  <span className="ov-legend-line-gold" />
                  SMA ({Math.min(20, candles.length)})
                </span>
              )}
              <span className="ov-legend-item">
                <span className="ov-legend-dot-up" />
                Up
              </span>
              <span className="ov-legend-item">
                <span className="ov-legend-dot-down" />
                Down
              </span>
            </div>
          </div>

          {loading && (
            <p className="ov-chart-message" role="status">
              Loading stored candle history...
            </p>
          )}

          {!loading && error && (
            <p className="ov-chart-message ov-text-negative" role="status">
              {error}
            </p>
          )}

          {!loading && !error && sources.length === 0 && (
            <p className="ov-chart-message">
              No completed candle sources are available for this timeframe.
            </p>
          )}

          {!loading && !error && sources.length > 0 && candles.length === 0 && (
            <p className="ov-chart-message">
              No completed candles are available for this source.
            </p>
          )}

          {!loading && !error && chart && (
            <svg
              viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
              className="ov-chart-svg"
              role="img"
              aria-label={`XAUUSD ${timeframe} candlestick chart showing ${candles.length} stored completed candles`}
            >
              {/* Grid */}
              <g stroke="#263443" strokeWidth="1" strokeDasharray="2 4" opacity="0.7">
                {chart.ticks.map((tick) => (
                  <line
                    key={`h-${tick.price}`}
                    x1="0"
                    y1={tick.y}
                    x2={PLOT_RIGHT}
                    y2={tick.y}
                  />
                ))}
                <line x1="0" y1={BASELINE_Y} x2={PLOT_RIGHT} y2={BASELINE_Y} strokeDasharray="0" />
                <line x1="160" y1="0" x2="160" y2={BASELINE_Y} />
                <line x1="360" y1="0" x2="360" y2={BASELINE_Y} />
                <line x1="560" y1="0" x2="560" y2={BASELINE_Y} />
                <line x1={PLOT_RIGHT} y1="0" x2={PLOT_RIGHT} y2={BASELINE_Y} strokeDasharray="0" />
              </g>

              {/* Volume bars */}
              <g opacity="0.35">
                {chart.items.map((item) => (
                  <rect
                    key={`v-${item.id}`}
                    x={item.bodyX}
                    y={BASELINE_Y - item.volHeight}
                    width={item.bodyWidth}
                    height={item.volHeight}
                    fill={item.bullish ? "#45B8A5" : "#D96B6B"}
                  />
                ))}
              </g>

              {/* Candlesticks */}
              <g>
                {chart.items.map((item) => {
                  const color = item.bullish ? "#45B8A5" : "#D96B6B";
                  return (
                    <g key={item.id}>
                      <line
                        x1={item.x}
                        y1={item.wickTop}
                        x2={item.x}
                        y2={item.wickBottom}
                        stroke={color}
                        strokeWidth="1.5"
                      />
                      <rect
                        x={item.bodyX}
                        y={item.bodyY}
                        width={item.bodyWidth}
                        height={item.bodyHeight}
                        fill={color}
                      />
                    </g>
                  );
                })}
              </g>

              {/* SMA(20) overlay */}
              {showSma && chart.smaPoints && (
                <polyline
                  fill="none"
                  stroke="#D6B15E"
                  strokeWidth="1.75"
                  strokeDasharray="6 4"
                  points={chart.smaPoints}
                />
              )}

              {/* Price axis */}
              <g fill="#8C9AA8" fontFamily="IBM Plex Mono, monospace" fontSize="11">
                {chart.ticks.map((tick) => (
                  <text key={`p-${tick.price}`} x={PLOT_RIGHT + 8} y={tick.y + 4}>
                    {formatPrice(tick.price)}
                  </text>
                ))}
                <rect
                  x={PLOT_RIGHT + 4}
                  y={chart.latestY - 10}
                  width="62"
                  height="20"
                  rx="4"
                  fill="#24221D"
                  stroke="#D6B15E"
                  strokeWidth="1"
                />
                <text
                  x={PLOT_RIGHT + 10}
                  y={chart.latestY + 4}
                  fill="#D6B15E"
                  fontWeight="500"
                >
                  {formatPrice(chart.latestClose)}
                </text>
              </g>

              {/* Time axis */}
              <g fill="#8C9AA8" fontFamily="IBM Plex Mono, monospace" fontSize="11">
                <text x={CHART_PADDING.left} y="332">
                  {formatTime(candles[0].timestamp)}
                </text>
                <text x={PLOT_RIGHT} y="332" textAnchor="end">
                  {formatTime(candles[candles.length - 1].timestamp)}
                </text>
              </g>
            </svg>
          )}
        </div>

        {/* 3 Stacked Parameter Cards (Right of Chart) */}
        <div className="ov-param-stack">
          <div className="ov-param-card">
            <div className="ov-param-top">
              <span className="ov-body-medium ov-text-secondary">Stored Candles</span>
              <span className={`ov-mono-md ${candles.length > 0 ? "ov-text-positive" : "ov-text-secondary"}`}>
                {candles.length} shown
              </span>
            </div>
            <div className="ov-progress-track">
              <div
                className="ov-progress-fill ov-bg-positive"
                style={{ width: `${loadedRatioPct}%` }}
              />
            </div>
            <span className="ov-mono-xs ov-text-secondary">
              {totalStoredBars > 0
                ? `${totalStoredBars} total ${timeframeLabel} bars (${selectedSource})`
                : `0 stored ${timeframeLabel} bars`}
            </span>
          </div>

          <div className="ov-param-card">
            <div className="ov-param-top">
              <span className="ov-body-medium ov-text-secondary">Portfolio Accounts</span>
              <strong className="ov-param-chip">{accountsCount}</strong>
            </div>
            <div className="ov-progress-track">
              <div
                className="ov-progress-fill ov-bg-gold"
                style={{ width: accountsCount > 0 ? "100%" : "0%" }}
              />
            </div>
            <span className="ov-mono-xs ov-text-secondary">Configured portfolio accounts</span>
          </div>

          <div className="ov-param-card">
            <div className="ov-param-top">
              <span className="ov-body-medium ov-text-secondary">Trading Engine</span>
              <span className="ov-param-chip">Inactive</span>
            </div>
            <div className="ov-progress-track">
              <div className="ov-progress-fill ov-bg-secondary" style={{ width: "0%" }} />
            </div>
            <span className="ov-mono-xs ov-text-secondary">
              Broker order execution disabled
            </span>
          </div>
        </div>
      </div>
    </article>
  );
}
