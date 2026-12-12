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
  refreshTrigger?: number;
  livePrice?: number | null;
  quoteFresh?: boolean;
  autoPoll?: boolean;
  onTimeframeChange?: (label: string) => void;
  onOpenTerminal?: () => void;
};

const TIMEFRAMES = [
  { label: "M1", value: "1m" },
  { label: "M5", value: "5m" },
  { label: "M15", value: "15m" },
  { label: "M30", value: "30m" },
  { label: "H1", value: "1h" },
  { label: "H4", value: "4h" },
  { label: "1D", value: "1d" },
];

const CANDLE_POLL_MS = 5_000;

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
  refreshTrigger = 0,
  livePrice = null,
  quoteFresh = false,
  autoPoll = true,
  onTimeframeChange,
  onOpenTerminal,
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
    let timerId: number | null = null;

    async function loadChart(silent = false) {
      if (!silent) {
        setLoading(true);
        setError("");
        setCandles([]);
      }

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
        if (!cancelled) {
          if (!silent) setLoading(false);
          if (autoPoll) {
            timerId = window.setTimeout(() => {
              if (!cancelled && document.visibilityState !== "hidden") {
                void loadChart(true);
              }
            }, CANDLE_POLL_MS);
          }
        }
      }
    }

    void loadChart(false);

    return () => {
      cancelled = true;
      if (timerId !== null) window.clearTimeout(timerId);
    };
  }, [authenticatedFetch, timeframe, refreshTrigger, autoPoll]);

  const hasFreshLivePrice =
    quoteFresh && livePrice !== null && Number.isFinite(livePrice) && livePrice > 0;

  const chart = useMemo(() => {
    if (candles.length === 0) return null;

    const values = candles.flatMap((candle) => [
      Number(candle.high),
      Number(candle.low),
    ]);
    if (hasFreshLivePrice && livePrice !== null) {
      values.push(livePrice);
    }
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
    const markerPrice =
      hasFreshLivePrice && livePrice !== null ? livePrice : latestClose;
    const latestY = Math.max(
      CHART_PADDING.top + 8,
      Math.min(BASELINE_Y - 14, y(markerPrice)),
    );

    return {
      items,
      ticks,
      smaPoints: smaCoords.join(" "),
      latestClose,
      markerPrice,
      latestY,
    };
  }, [candles, hasFreshLivePrice, livePrice]);

  const latestCandle = candles.length > 0 ? candles[candles.length - 1] : null;
  const displayPrice = chart ? chart.markerPrice : null;

  return (
    <article className="ov-panel aq-chart-panel" aria-label="XAUUSD candlestick chart">
      {/* Chart Header */}
      <header className="aq-chart-topbar">
        <div className="ov-chart-title-group">
          <h2 className="ov-panel-title">XAUUSD Candlestick Chart</h2>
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

          {onOpenTerminal && (
            <button
              type="button"
              aria-label="Open full Market Terminal"
              title="Open full Market Terminal"
              className="ov-icon-btn"
              onClick={onOpenTerminal}
            >
              <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">
                open_in_full
              </span>
            </button>
          )}
        </div>
      </header>

      {/* Chart Body: Full-Width Live MT5 Canvas */}
      <div className="aq-chart-canvas">
        <div className="ov-chart-legend-bar">
          <div className="aq-chart-subhead">
            <span className="ov-text-gold ov-body-medium">XAUUSD</span>
            <span className="ov-text-secondary ov-body-md">
              · {timeframeLabel} Completed Candles
            </span>
            <span className="ov-mono-xs ov-text-secondary">
              {latestCandle
                ? `O: ${formatPrice(Number(latestCandle.open))}  H: ${formatPrice(Number(latestCandle.high))}  L: ${formatPrice(Number(latestCandle.low))}  C: ${formatPrice(Number(latestCandle.close))}`
                : ""}
            </span>
          </div>
          <div className="ov-chart-legend-items">
            <span className="aq-insights-pill">
              {selectedSource ? `SOURCE: ${selectedSource.toUpperCase()}` : "STORED CANDLES"}
            </span>
            {showSma && chart?.smaPoints && (
              <span className="ov-legend-item ov-text-gold">
                <span className="ov-legend-line-gold" />
                SMA ({Math.min(20, candles.length)})
              </span>
            )}
          </div>
        </div>

        {loading && (
          <p className="ov-chart-message" role="status">
            Connecting to real-time MT5 candles...
          </p>
        )}

        {!loading && error && (
          <p className="ov-chart-message ov-text-negative" role="status">
            {error}
          </p>
        )}

        {!loading && !error && sources.length === 0 && (
          <p className="ov-chart-message">
            No live MT5 candle sources are available for this timeframe yet.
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

              {/* Live MT5 price line (only rendered when quote is fresh) */}
              {hasFreshLivePrice && (
                <g>
                  <line
                    x1="0"
                    y1={chart.latestY}
                    x2={PLOT_RIGHT}
                    y2={chart.latestY}
                    stroke="#3FB984"
                    strokeWidth="1.25"
                    strokeDasharray="4 3"
                    opacity="0.9"
                  />
                  <circle cx={PLOT_RIGHT} cy={chart.latestY} r="3.5" fill="#3FB984" />
                </g>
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
                  fill={hasFreshLivePrice ? "#132922" : "#24221D"}
                  stroke={hasFreshLivePrice ? "#3FB984" : "#D6B15E"}
                  strokeWidth="1"
                />
                <text
                  x={PLOT_RIGHT + 10}
                  y={chart.latestY + 4}
                  fill={hasFreshLivePrice ? "#3FB984" : "#D6B15E"}
                  fontWeight="500"
                >
                  {displayPrice !== null ? formatPrice(displayPrice) : "—"}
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
    </article>
  );
}
