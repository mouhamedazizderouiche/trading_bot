import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import {
  TIMEFRAME_SPECS,
  aggregateCandles,
  analyzeDataIntegrity,
  analyzeMarket,
  buildCandlesCsv,
  computeBollinger,
  computeEMA,
  computeMarketStats,
  computeSMA,
  computeVWAP,
  filterBySession,
  normalizeCandles,
  type NormalizedCandle,
  type SessionFilter,
  type StoredCandle,
} from "./marketDataAnalytics";
import {
  emitMt5Notification,
  playAnalysisChime,
  playLevelPlotPing,
  playMt5Alert,
  playMt5Connect,
  playMt5OrderOk,
  playPriceTick,
  playUiClick,
  readSoundEnabled,
  writeSoundEnabled,
} from "./soundEffects";

type MarketQuote = {
  id: number;
  instrument: string;
  bid: string | number;
  ask: string | number;
  timestamp: string;
  source: string;
  sequence: number | null;
};

type CandleSource = {
  source: string;
  candle_count: number;
  latest_candle_at: string | null;
};

type ChartType = "candlestick" | "bar" | "line" | "area";
type RangePreset = "latest" | "today" | "yesterday" | "7d" | "30d" | "90d" | "180d" | "365d" | "all" | "custom";

type IndicatorConfig = {
  sma: boolean;
  smaPeriod: number;
  ema: boolean;
  emaPeriod: number;
  vwap: boolean;
  bb: boolean;
  bbPeriod: number;
  volume: boolean;
};

type HorizontalDrawing = {
  id: string;
  price: number;
  label: string;
  color: string;
};

type Props = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
  quote: MarketQuote | null;
  quoteAge: { label: string; fresh: boolean } | null;
  refreshTrigger?: number;
  onTimeframeChange?: (label: string) => void;
};

const INDICATOR_STORAGE_KEY = "xau-md-indicators-v1";
const DRAWINGS_STORAGE_PREFIX = "xau-md-drawings-v1";

const DEFAULT_INDICATORS: IndicatorConfig = {
  sma: true,
  smaPeriod: 20,
  ema: false,
  emaPeriod: 50,
  vwap: false,
  bb: false,
  bbPeriod: 20,
  volume: true,
};

function loadIndicators(): IndicatorConfig {
  try {
    const raw = window.localStorage.getItem(INDICATOR_STORAGE_KEY);
    if (!raw) return DEFAULT_INDICATORS;
    return { ...DEFAULT_INDICATORS, ...(JSON.parse(raw) as Partial<IndicatorConfig>) };
  } catch {
    return DEFAULT_INDICATORS;
  }
}

function loadDrawings(key: string): HorizontalDrawing[] {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function fmtPrice(v: number | string | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(2) : "—";
}

function fmtUtc(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export default function MarketDataTerminal({
  authenticatedFetch,
  quote,
  quoteAge,
  refreshTrigger = 0,
  onTimeframeChange,
}: Props) {
  const [timeframeId, setTimeframeId] = useState("15m");
  const [chartType, setChartType] = useState<ChartType>("candlestick");
  const [rangePreset, setRangePreset] = useState<RangePreset>("latest");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [sessionFilter, setSessionFilter] = useState<SessionFilter>("all");
  const [sources, setSources] = useState<CandleSource[]>([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [rawCandles, setRawCandles] = useState<NormalizedCandle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const [showIndicatorsMenu, setShowIndicatorsMenu] = useState(false);
  const [showDrawingsMenu, setShowDrawingsMenu] = useState(false);
  const [indicators, setIndicators] = useState<IndicatorConfig>(loadIndicators);

  // Drawings (horizontal price levels persisted per instrument + timeframe)
  const drawingStorageKey = `${DRAWINGS_STORAGE_PREFIX}:XAUUSD:${timeframeId}`;
  const [drawings, setDrawings] = useState<HorizontalDrawing[]>(() =>
    loadDrawings(`${DRAWINGS_STORAGE_PREFIX}:XAUUSD:15m`),
  );
  const [newLinePrice, setNewLinePrice] = useState("");
  const [newLineLabel, setNewLineLabel] = useState("Key Level");

  // Hover inspection
  const [hoveredCandle, setHoveredCandle] = useState<NormalizedCandle | null>(null);

  // Historical Replay
  const [replayActive, setReplayActive] = useState(false);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const [replayIndex, setReplayIndex] = useState(0);
  const [replaySpeedMs, setReplaySpeedMs] = useState(600);

  // Historical table search + pagination
  const [tableSearch, setTableSearch] = useState("");
  const [tablePage, setTablePage] = useState(1);
  const [jumpDateInput, setJumpDateInput] = useState("");

  // Refs for Lightweight Charts
  const terminalRef = useRef<HTMLDivElement | null>(null);
  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const chartApiRef = useRef<IChartApi | null>(null);
  const mainSeriesRef = useRef<ISeriesApi<"Candlestick" | "Bar" | "Line" | "Area"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const livePriceLineRef = useRef<IPriceLine | null>(null);
  const formingBarRef = useRef<{
    time: number;
    open: number;
    high: number;
    low: number;
    close: number;
  } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [soundEnabled, setSoundEnabled] = useState<boolean>(() => readSoundEnabled());
  const [showAnalysisPanel, setShowAnalysisPanel] = useState(true);
  const [deskTab, setDeskTab] = useState<"analysis" | "stats" | "candles">("analysis");
  const [priceFlash, setPriceFlash] = useState<"up" | "down" | null>(null);
  const prevBidRef = useRef<number | null>(null);

  useEffect(() => {
    const bidNum = quote ? Number(quote.bid) : NaN;
    if (!Number.isFinite(bidNum)) return;
    if (prevBidRef.current !== null && prevBidRef.current !== bidNum) {
      const dir = bidNum > prevBidRef.current ? "up" : "down";
      setPriceFlash(dir);
      playPriceTick(soundEnabled, dir);
      const t = window.setTimeout(() => setPriceFlash(null), 650);
      prevBidRef.current = bidNum;
      return () => window.clearTimeout(t);
    }
    prevBidRef.current = bidNum;
  }, [quote, soundEnabled]);

  const activeSpec = useMemo(
    () => TIMEFRAME_SPECS.find((t) => t.id === timeframeId) ?? TIMEFRAME_SPECS[5],
    [timeframeId],
  );

  useEffect(() => {
    onTimeframeChange?.(activeSpec.label);
  }, [activeSpec.label, onTimeframeChange]);

  useEffect(() => {
    try {
      window.localStorage.setItem(INDICATOR_STORAGE_KEY, JSON.stringify(indicators));
    } catch {
      // Ignore storage quota errors
    }
  }, [indicators]);

  useEffect(() => {
    setDrawings(loadDrawings(drawingStorageKey));
  }, [drawingStorageKey]);

  const persistDrawings = useCallback(
    (next: HorizontalDrawing[]) => {
      setDrawings(next);
      try {
        window.localStorage.setItem(drawingStorageKey, JSON.stringify(next));
      } catch {
        // Ignore storage errors
      }
    },
    [drawingStorageKey],
  );

  // Fetch sources + real historical candles from existing FastAPI endpoints (with 5s silent auto-refresh in latest mode)
  useEffect(() => {
    let cancelled = false;
    let pollTimerId: number | null = null;

    async function loadMarketData(silent: boolean) {
      if (!silent) {
        setLoading(true);
        setError("");
      }

      try {
        const srcParams = new URLSearchParams({
          instrument: "XAUUSD",
          timeframe: activeSpec.nativeValue,
          min_candles: "1",
        });
        const srcResp = await authenticatedFetch(
          `/api/v1/market-data/sources?${srcParams.toString()}`,
        );
        if (!srcResp.ok) throw new Error(`Unable to load candle sources (HTTP ${srcResp.status}).`);

        const srcJson: CandleSource[] = await srcResp.json();
        if (cancelled) return;
        setSources(srcJson);

        if (srcJson.length === 0) {
          if (!silent) {
            setSelectedSource("");
            setRawCandles([]);
          }
          return;
        }

        const preferredMt5 = srcJson.find((s) => s.source.toLowerCase() === "mt5");
        const activeSource = srcJson.some((s) => s.source === selectedSource)
          ? selectedSource
          : (preferredMt5 ?? srcJson[0]).source;
        if (activeSource !== selectedSource) {
          setSelectedSource(activeSource);
        }

        let url = "";
        if (rangePreset === "latest") {
          const params = new URLSearchParams({
            instrument: "XAUUSD",
            timeframe: activeSpec.nativeValue,
            source: activeSource,
            limit: activeSpec.kind === "aggregated" ? "1000" : "300",
          });
          url = `/api/v1/market-data/candles/latest?${params.toString()}`;
        } else {
          const now = new Date();
          let startIso: string | null = null;
          let endIso: string | null = null;

          if (rangePreset === "today") {
            startIso = new Date(
              Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
            ).toISOString();
          } else if (rangePreset === "yesterday") {
            const yStart = new Date(
              Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - 1),
            );
            const yEnd = new Date(
              Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
            );
            startIso = yStart.toISOString();
            endIso = yEnd.toISOString();
          } else if (rangePreset === "7d") {
            startIso = new Date(now.getTime() - 7 * 86400_000).toISOString();
          } else if (rangePreset === "30d") {
            startIso = new Date(now.getTime() - 30 * 86400_000).toISOString();
          } else if (rangePreset === "90d") {
            startIso = new Date(now.getTime() - 90 * 86400_000).toISOString();
          } else if (rangePreset === "180d") {
            startIso = new Date(now.getTime() - 180 * 86400_000).toISOString();
          } else if (rangePreset === "365d") {
            startIso = new Date(now.getTime() - 365 * 86400_000).toISOString();
          } else if (rangePreset === "custom") {
            if (customStart) startIso = new Date(`${customStart}:00Z`).toISOString();
            if (customEnd) endIso = new Date(`${customEnd}:00Z`).toISOString();
          }

          const params = new URLSearchParams({
            instrument: "XAUUSD",
            timeframe: activeSpec.nativeValue,
            source: activeSource,
            limit: "5000",
          });
          if (startIso) params.set("start", startIso);
          if (endIso) params.set("end", endIso);
          url = `/api/v1/market-data/candles?${params.toString()}`;
        }

        const candleResp = await authenticatedFetch(url);
        if (!candleResp.ok) {
          throw new Error(`Unable to load stored candles (HTTP ${candleResp.status}).`);
        }
        const candleJson: StoredCandle[] = await candleResp.json();
        if (cancelled) return;

        const normalized = normalizeCandles(candleJson);
        setRawCandles((prev) => {
          if (
            silent &&
            prev.length === normalized.length &&
            prev.length > 0 &&
            prev[prev.length - 1].timeSec === normalized[normalized.length - 1].timeSec &&
            prev[prev.length - 1].close === normalized[normalized.length - 1].close
          ) {
            return prev;
          }
          return normalized;
        });
        if (!silent) {
          setTablePage(1);
          setReplayActive(false);
          setReplayPlaying(false);
        }
      } catch (err) {
        if (!cancelled && !silent) {
          setError(err instanceof Error ? err.message : "Failed to load market data.");
          setRawCandles([]);
        }
      } finally {
        if (!cancelled) {
          if (!silent) setLoading(false);
          if (rangePreset === "latest") {
            pollTimerId = window.setTimeout(() => {
              if (!cancelled && document.visibilityState !== "hidden") {
                void loadMarketData(true);
              }
            }, 5_000);
          }
        }
      }
    }

    void loadMarketData(false);
    return () => {
      cancelled = true;
      if (pollTimerId !== null) window.clearTimeout(pollTimerId);
    };
  }, [
    authenticatedFetch,
    activeSpec.nativeValue,
    activeSpec.kind,
    selectedSource,
    rangePreset,
    customStart,
    customEnd,
    refreshTrigger,
    reloadNonce,
  ]);

  // Derived candles: aggregated -> session filtered -> replay sliced
  const processedCandles = useMemo(() => {
    const agg = aggregateCandles(rawCandles, activeSpec);
    return filterBySession(agg, sessionFilter);
  }, [rawCandles, activeSpec, sessionFilter]);

  const visibleCandles = useMemo(() => {
    if (!replayActive) return processedCandles;
    return processedCandles.slice(0, Math.max(1, Math.min(replayIndex, processedCandles.length)));
  }, [processedCandles, replayActive, replayIndex]);

  const candleByTime = useMemo(() => {
    const m = new Map<number, NormalizedCandle>();
    for (const c of visibleCandles) m.set(c.timeSec, c);
    return m;
  }, [visibleCandles]);

  // Replay timer
  useEffect(() => {
    if (!replayActive || !replayPlaying) return;
    const id = window.setInterval(() => {
      setReplayIndex((idx) => {
        if (idx >= processedCandles.length) {
          setReplayPlaying(false);
          return idx;
        }
        return idx + 1;
      });
    }, replaySpeedMs);
    return () => window.clearInterval(id);
  }, [replayActive, replayPlaying, replaySpeedMs, processedCandles.length]);

  // Mount & update Lightweight Charts
  useEffect(() => {
    const container = chartContainerRef.current;
    if (!container || visibleCandles.length === 0) return;

    const chart = createChart(container, {
      layout: {
        background: {
          type: ColorType.VerticalGradient,
          topColor: "#0b1220",
          bottomColor: "#05080f",
        },
        textColor: "#8fa1b5",
        fontFamily: '"JetBrains Mono", "IBM Plex Mono", monospace',
        fontSize: 11,
      },
      watermark: {
        visible: true,
        fontSize: 44,
        horzAlign: "center",
        vertAlign: "center",
        color: "rgba(245, 198, 92, 0.045)",
        text: `XAUUSD · ${activeSpec.label}`,
      },
      grid: {
        vertLines: { color: "rgba(148, 163, 184, 0.06)", style: LineStyle.Dotted },
        horzLines: { color: "rgba(148, 163, 184, 0.06)", style: LineStyle.Dotted },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: "rgba(245, 198, 92, 0.7)",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: "#d49c37",
        },
        horzLine: {
          color: "rgba(245, 198, 92, 0.7)",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: "#d49c37",
        },
      },
      rightPriceScale: {
        borderColor: "rgba(245, 198, 92, 0.14)",
        scaleMargins: { top: 0.12, bottom: indicators.volume ? 0.22 : 0.08 },
      },
      timeScale: {
        borderColor: "rgba(245, 198, 92, 0.14)",
        timeVisible: true,
        secondsVisible: false,
      },
      width: container.clientWidth,
      height: 540,
    });
    chartApiRef.current = chart;

    // Main price series
    let mainSeries: ISeriesApi<"Candlestick" | "Bar" | "Line" | "Area">;
    if (chartType === "candlestick") {
      mainSeries = chart.addCandlestickSeries({
        upColor: "#2dd4bf",
        downColor: "#fb7185",
        borderUpColor: "#34d399",
        borderDownColor: "#f87171",
        wickUpColor: "#34d399",
        wickDownColor: "#fb7185",
      });
      mainSeries.setData(
        visibleCandles.map((c) => ({
          time: c.timeSec as UTCTimestamp,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        })),
      );
    } else if (chartType === "bar") {
      mainSeries = chart.addBarSeries({
        upColor: "#45B8A5",
        downColor: "#D96B6B",
      });
      mainSeries.setData(
        visibleCandles.map((c) => ({
          time: c.timeSec as UTCTimestamp,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        })),
      );
    } else if (chartType === "line") {
      mainSeries = chart.addLineSeries({ color: "#f5c65c", lineWidth: 2 });
      mainSeries.setData(
        visibleCandles.map((c) => ({ time: c.timeSec as UTCTimestamp, value: c.close })),
      );
    } else {
      mainSeries = chart.addAreaSeries({
        lineColor: "#f5c65c",
        topColor: "rgba(245, 198, 92, 0.36)",
        bottomColor: "rgba(245, 198, 92, 0.01)",
        lineWidth: 2,
      });
      mainSeries.setData(
        visibleCandles.map((c) => ({ time: c.timeSec as UTCTimestamp, value: c.close })),
      );
    }
    mainSeriesRef.current = mainSeries;

    // Volume histogram
    if (indicators.volume) {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "",
      });
      volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      volSeries.setData(
        visibleCandles.map((c) => ({
          time: c.timeSec as UTCTimestamp,
          value: c.volume,
          color: c.close >= c.open ? "rgba(69, 184, 165, 0.35)" : "rgba(217, 107, 107, 0.35)",
        })),
      );
    }

    // Calculated Technical Indicator overlays
    if (indicators.sma) {
      const pts = computeSMA(visibleCandles, indicators.smaPeriod);
      if (pts.length > 0) {
        const s = chart.addLineSeries({
          color: "#D6B15E",
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          priceLineVisible: false,
        });
        s.setData(pts.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      }
    }

    if (indicators.ema) {
      const pts = computeEMA(visibleCandles, indicators.emaPeriod);
      if (pts.length > 0) {
        const s = chart.addLineSeries({
          color: "#5EA6D6",
          lineWidth: 2,
          priceLineVisible: false,
        });
        s.setData(pts.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      }
    }

    if (indicators.vwap) {
      const pts = computeVWAP(visibleCandles);
      if (pts.length > 0) {
        const s = chart.addLineSeries({
          color: "#B48EAD",
          lineWidth: 1,
          priceLineVisible: false,
        });
        s.setData(pts.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      }
    }

    if (indicators.bb) {
      const bb = computeBollinger(visibleCandles, indicators.bbPeriod, 2);
      if (bb.upper.length > 0) {
        const up = chart.addLineSeries({
          color: "rgba(140, 154, 168, 0.7)",
          lineWidth: 1,
          priceLineVisible: false,
        });
        const lo = chart.addLineSeries({
          color: "rgba(140, 154, 168, 0.7)",
          lineWidth: 1,
          priceLineVisible: false,
        });
        up.setData(bb.upper.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
        lo.setData(bb.lower.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      }
    }

    // Horizontal drawings
    priceLinesRef.current = drawings.map((d) =>
      mainSeries.createPriceLine({
        price: d.price,
        color: d.color,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: d.label,
      }),
    );

    chart.subscribeCrosshairMove((param) => {
      if (!param.time || typeof param.time !== "number") {
        setHoveredCandle(null);
        return;
      }
      setHoveredCandle(candleByTime.get(param.time) ?? null);
    });

    if (autoScroll) {
      chart.timeScale().fitContent();
    }

    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w && w > 0) chart.applyOptions({ width: Math.floor(w) });
    });
    ro.observe(container);

    return () => {
      ro.disconnect();
      chart.remove();
      chartApiRef.current = null;
      mainSeriesRef.current = null;
      priceLinesRef.current = [];
      livePriceLineRef.current = null;
      formingBarRef.current = null;
    };
  }, [visibleCandles, chartType, indicators, drawings, autoScroll, candleByTime]);

  // Real-time MT5 live price line + live forming candle on the Lightweight Chart
  useEffect(() => {
    const series = mainSeriesRef.current;
    if (!series) return;

    if (livePriceLineRef.current) {
      try {
        series.removePriceLine(livePriceLineRef.current);
      } catch {
        // Ignore if chart was already disposed
      }
      livePriceLineRef.current = null;
    }

    if (replayActive || !quoteAge?.fresh || !quote) return;
    const bidNum = Number(quote.bid);
    const askNum = Number(quote.ask);
    const mid = Number.isFinite(bidNum) && Number.isFinite(askNum) ? (bidNum + askNum) / 2 : NaN;
    if (!Number.isFinite(mid) || mid <= 0) return;

    livePriceLineRef.current = series.createPriceLine({
      price: mid,
      color: "#3FB984",
      lineWidth: 2,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: "LIVE MT5",
    });

    // Update the live forming candle on the canvas in "latest" mode for intraday/daily timeframes
    if (rangePreset === "latest" && visibleCandles.length > 0 && activeSpec.intervalSeconds <= 86400) {
      const tickMs = Date.parse(quote.timestamp);
      if (Number.isFinite(tickMs)) {
        const tickSec = Math.floor(tickMs / 1000);
        const bucketSec =
          Math.floor(tickSec / activeSpec.intervalSeconds) * activeSpec.intervalSeconds;
        const lastCompleted = visibleCandles[visibleCandles.length - 1];

        if (bucketSec > lastCompleted.timeSec) {
          const prev = formingBarRef.current;
          const nextBar =
            prev && prev.time === bucketSec
              ? {
                  time: bucketSec,
                  open: prev.open,
                  high: Math.max(prev.high, mid),
                  low: Math.min(prev.low, mid),
                  close: mid,
                }
              : {
                  time: bucketSec,
                  open: lastCompleted.close,
                  high: Math.max(lastCompleted.close, mid),
                  low: Math.min(lastCompleted.close, mid),
                  close: mid,
                };

          formingBarRef.current = nextBar;
          try {
            if (chartType === "candlestick" || chartType === "bar") {
              (series as ISeriesApi<"Candlestick" | "Bar">).update({
                time: nextBar.time as UTCTimestamp,
                open: nextBar.open,
                high: nextBar.high,
                low: nextBar.low,
                close: nextBar.close,
              });
            } else {
              (series as ISeriesApi<"Line" | "Area">).update({
                time: nextBar.time as UTCTimestamp,
                value: nextBar.close,
              });
            }
          } catch {
            // Ignore transient chart disposal/order mismatches
          }
        }
      }
    }
  }, [quote, quoteAge?.fresh, replayActive, rangePreset, visibleCandles, chartType, activeSpec.intervalSeconds]);

  // Zoom & navigation helpers
  const zoomChart = (factor: number) => {
    const ts = chartApiRef.current?.timeScale();
    const range = ts?.getVisibleLogicalRange();
    if (!ts || !range) return;
    const center = (range.from + range.to) / 2;
    const half = ((range.to - range.from) / 2) * factor;
    ts.setVisibleLogicalRange({ from: center - half, to: center + half });
  };

  const fitAll = () => chartApiRef.current?.timeScale().fitContent();
  const jumpLatest = () => chartApiRef.current?.timeScale().scrollToRealTime();

  const toggleFullscreen = () => {
    const el = terminalRef.current;
    if (!el) return;
    if (document.fullscreenElement) {
      void document.exitFullscreen();
    } else {
      void el.requestFullscreen?.();
    }
  };

  const jumpToTimestamp = (sec: number) => {
    const idx = visibleCandles.findIndex((c) => c.timeSec >= sec);
    if (idx === -1) return;
    const ts = chartApiRef.current?.timeScale();
    ts?.setVisibleLogicalRange({ from: Math.max(0, idx - 25), to: idx + 25 });
  };

  const handleJumpDateSubmit = () => {
    if (!jumpDateInput) return;
    const ms = Date.parse(`${jumpDateInput}:00Z`);
    if (Number.isFinite(ms)) jumpToTimestamp(Math.floor(ms / 1000));
  };

  const handleAddDrawing = () => {
    const parsed = Number(newLinePrice || hoveredCandle?.close || visibleCandles[visibleCandles.length - 1]?.close);
    if (!Number.isFinite(parsed) || parsed <= 0) return;
    const next: HorizontalDrawing = {
      id: `hl-${Date.now()}`,
      price: parsed,
      label: newLineLabel.trim() || "Level",
      color: "#D6B15E",
    };
    persistDrawings([...drawings, next]);
    setNewLinePrice("");
  };

  const handleExportCsv = () => {
    if (visibleCandles.length === 0) return;
    const csv = buildCandlesCsv(visibleCandles, "XAUUSD", activeSpec.label);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `XAUUSD_${activeSpec.label}_${selectedSource || "mt5"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Analytics
  const integrity = useMemo(
    () => analyzeDataIntegrity(visibleCandles, activeSpec.intervalSeconds),
    [visibleCandles, activeSpec.intervalSeconds],
  );
  const stats = useMemo(() => computeMarketStats(visibleCandles), [visibleCandles]);
  const analysis = useMemo(() => analyzeMarket(visibleCandles), [visibleCandles]);
  const activeSourceMeta = sources.find((s) => s.source === selectedSource);

  const nowUtc = new Date();
  const utcDay = nowUtc.getUTCDay();
  const utcHour = nowUtc.getUTCHours();
  const isWeekendClosed =
    utcDay === 6 || (utcDay === 5 && utcHour >= 21) || (utcDay === 0 && utcHour < 22);

  const handleToggleSound = () => {
    const next = !soundEnabled;
    setSoundEnabled(next);
    writeSoundEnabled(next);
    if (next) {
      playMt5Connect(true);
      emitMt5Notification(
        "connect",
        "MT5 Audio Enabled",
        "Calm low-fatigue acoustic alerts active.",
      );
    }
  };

  const handleRunAnalysis = () => {
    setShowAnalysisPanel((v) => !v);
    playAnalysisChime(soundEnabled);
  };

  const handlePlotSupportResistance = () => {
    if (!analysis) return;
    const cleaned = drawings.filter(
      (d) => !["Auto R1", "Auto Pivot", "Auto S1"].includes(d.label),
    );
    const next: HorizontalDrawing[] = [
      ...cleaned,
      { id: `sr-r1-${Date.now()}`, price: Number(analysis.resistance1.toFixed(2)), label: "Auto R1", color: "#D86C6C" },
      { id: `sr-pv-${Date.now()}`, price: Number(analysis.pivot.toFixed(2)), label: "Auto Pivot", color: "#D6B15E" },
      { id: `sr-s1-${Date.now()}`, price: Number(analysis.support1.toFixed(2)), label: "Auto S1", color: "#3FB984" },
    ];
    persistDrawings(next);
    playLevelPlotPing(soundEnabled);
  };

  const displayCandle = hoveredCandle ?? visibleCandles[visibleCandles.length - 1] ?? null;
  const spread =
    quote && Number.isFinite(Number(quote.ask) - Number(quote.bid))
      ? Number(quote.ask) - Number(quote.bid)
      : null;

  // Historical table filtering & pagination
  const filteredTableCandles = useMemo(() => {
    const rev = [...visibleCandles].reverse();
    if (!tableSearch.trim()) return rev;
    const q = tableSearch.trim().toLowerCase();
    return rev.filter((c) => fmtUtc(c.timestamp).toLowerCase().includes(q));
  }, [visibleCandles, tableSearch]);

  const PAGE_SIZE = 20;
  const totalPages = Math.max(1, Math.ceil(filteredTableCandles.length / PAGE_SIZE));
  const pagedCandles = filteredTableCandles.slice((tablePage - 1) * PAGE_SIZE, tablePage * PAGE_SIZE);

  return (
    <div ref={terminalRef} className="mdt-root">
      {/* A. MARKET HEADER BAR */}
      <section className="ov-panel mdt-header-bar mdt-glass-header" aria-label="XAUUSD live market bar">
        <div className="mdt-header-left">
          <div className="ov-title-row">
            <img src="/market-terminal-3d.jpg" alt="" className="mdt26-prism-img" aria-hidden="true" />
            <span className="mdt-symbol">XAUUSD</span>
            <span className="ov26-demo-pill">{activeSpec.label}</span>
            <span className={`ov26-feed-badge ${quoteAge?.fresh ? "is-live" : "is-stale"}`}>
              {quoteAge?.fresh
                ? `LIVE · ${quoteAge.label}`
                : isWeekendClosed
                  ? "WEEKEND"
                  : quoteAge
                    ? `STALE · ${quoteAge.label}`
                    : "OFFLINE"}
            </span>
          </div>
          <div className="mdt-quote-strip">
            <span className={priceFlash === "up" ? "mdt-flash-up" : priceFlash === "down" ? "mdt-flash-down" : ""}>
              BID <strong className="ov-text-primary">{fmtPrice(quote?.bid)}</strong>
            </span>
            <span className={priceFlash === "up" ? "mdt-flash-up" : priceFlash === "down" ? "mdt-flash-down" : ""}>
              ASK <strong className="ov-text-primary">{fmtPrice(quote?.ask)}</strong>
            </span>
            <span>SPREAD <strong className="ov-text-gold">{spread !== null ? `${spread.toFixed(2)} pts` : "—"}</strong></span>
            <span>
              PERIOD{" "}
              <strong className={stats && stats.periodChange >= 0 ? "ov-text-positive" : "ov-text-negative"}>
                {stats ? `${stats.periodChange >= 0 ? "+" : ""}${stats.periodChange.toFixed(2)} (${stats.periodChangePct.toFixed(2)}%)` : "—"}
              </strong>
            </span>
          </div>
        </div>

        <div className="mdt-header-right">
          <button
            type="button"
            className={`mdt-analyze-btn ${showAnalysisPanel ? "active" : ""}`}
            onClick={handleRunAnalysis}
            disabled={visibleCandles.length < 5}
            title="Toggle client-side technical analysis panel (research only)"
          >
            <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">auto_awesome</span>
            <span>{showAnalysisPanel ? "Hide Analysis" : "Technical Analysis"}</span>
          </button>

          <button
            type="button"
            className={`mdt-sfx-btn ${soundEnabled ? "is-on" : ""}`}
            onClick={handleToggleSound}
            aria-pressed={soundEnabled}
            title={soundEnabled ? "Disable MT5 sound effects" : "Enable MT5 sound effects"}
          >
            <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">
              {soundEnabled ? "volume_up" : "volume_off"}
            </span>
            <span>MT5 SFX {soundEnabled ? "ON" : "OFF"}</span>
          </button>

          {soundEnabled && (
            <button
              type="button"
              className="mdt-sfx-btn"
              onClick={() => {
                playMt5OrderOk(true);
                emitMt5Notification(
                  "ok",
                  "MT5 Journal · Acoustic Check",
                  "Warm trading-psychology confirmation tone active.",
                );
              }}
              onDoubleClick={() => {
                playMt5Alert(true);
                emitMt5Notification(
                  "alert",
                  "MT5 Price Alert Preview",
                  "Calm focused alert chime verified.",
                );
              }}
              title="Click to test MT5 confirmation notification (double-click for MT5 alert)"
            >
              <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">
                notifications_active
              </span>
              <span>Test</span>
            </button>
          )}

          <label className="mdt-inline-field">
            <span className="ov-label-sm">SOURCE</span>
            <select
              className="mdt-select"
              value={selectedSource}
              onChange={(e) => {
                playUiClick(soundEnabled);
                setSelectedSource(e.target.value);
              }}
              disabled={sources.length === 0}
            >
              {sources.length === 0 && <option value="">No source</option>}
              {sources.map((s) => (
                <option key={s.source} value={s.source}>
                  {s.source} ({s.candle_count} bars)
                </option>
              ))}
            </select>
          </label>

          <button
            type="button"
            className="ov-sma-btn active"
            onClick={() => {
              playUiClick(soundEnabled);
              handleExportCsv();
            }}
            disabled={visibleCandles.length === 0}
          >
            <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">download</span>
            <span>CSV</span>
          </button>

          <button
            type="button"
            className="ov-icon-btn"
            aria-label="Reload candles"
            onClick={() => {
              playUiClick(soundEnabled);
              setReloadNonce((n) => n + 1);
            }}
            disabled={loading}
          >
            <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">refresh</span>
          </button>
        </div>
      </section>

      {/* A2. LIVE QUOTE 4-CARD STRIP */}
      <div className="mdt26-quote-cards">
        <div className={`mdt26-qcard ${priceFlash === "up" ? "mdt-flash-up" : priceFlash === "down" ? "mdt-flash-down" : ""}`}>
          <span>BID</span>
          <strong className="is-pos">{fmtPrice(quote?.bid)}</strong>
        </div>
        <div className={`mdt26-qcard ${priceFlash === "up" ? "mdt-flash-up" : priceFlash === "down" ? "mdt-flash-down" : ""}`}>
          <span>ASK</span>
          <strong className="is-gold">{fmtPrice(quote?.ask)}</strong>
        </div>
        <div className="mdt26-qcard">
          <span>SPREAD</span>
          <strong>{spread !== null ? `${spread.toFixed(2)} pts` : "—"}</strong>
        </div>
        <div className="mdt26-qcard">
          <span>PERIOD</span>
          <strong className={stats && stats.periodChange >= 0 ? "is-pos" : "is-neg"}>
            {stats ? `${stats.periodChange >= 0 ? "+" : ""}${stats.periodChangePct.toFixed(2)}%` : "—"}
          </strong>
        </div>
      </div>

      {/* B. CHART TOOLBAR (Timeframes, Chart Types, Quick Overlays, Zoom, Replay) */}
      <section className="ov-panel mdt-toolbar" aria-label="Chart controls">
        {/* Row 1: Timeframes + Chart Type + Zoom */}
        <div className="mdt-toolbar-row">
          <div className="mdt-tf-scroll" role="tablist" aria-label="Timeframes">
            {TIMEFRAME_SPECS.map((tf) => (
              <button
                key={tf.id}
                type="button"
                role="tab"
                aria-selected={tf.id === timeframeId}
                className={`ov-tf-btn ${tf.id === timeframeId ? "active" : ""}`}
                title={`${tf.label} (${tf.kind})`}
                onClick={() => {
                  playUiClick(soundEnabled);
                  setTimeframeId(tf.id);
                }}
              >
                {tf.label}
              </button>
            ))}
          </div>

          <div className="mdt-btn-group">
            {(["candlestick", "bar", "line", "area"] as ChartType[]).map((ct) => (
              <button
                key={ct}
                type="button"
                className={`ov-tf-btn ${chartType === ct ? "active" : ""}`}
                onClick={() => {
                  playUiClick(soundEnabled);
                  setChartType(ct);
                }}
              >
                {ct === "candlestick" ? "Candles" : ct === "bar" ? "OHLC" : ct === "line" ? "Line" : "Area"}
              </button>
            ))}
          </div>

          <div className="mdt-btn-group">
            <button type="button" className="ov-tf-btn" onClick={() => zoomChart(0.75)} title="Zoom in">+</button>
            <button type="button" className="ov-tf-btn" onClick={() => zoomChart(1.35)} title="Zoom out">−</button>
            <button type="button" className="ov-tf-btn" onClick={fitAll} title="Fit all data">Fit</button>
            <button type="button" className="ov-tf-btn" onClick={jumpLatest} title="Jump to latest">Latest</button>
            <button
              type="button"
              className={`ov-tf-btn ${autoScroll ? "active" : ""}`}
              onClick={() => setAutoScroll((v) => !v)}
              title="Toggle auto-fit on load"
            >
              Auto
            </button>
            <button type="button" className="ov-tf-btn" onClick={toggleFullscreen} title="Fullscreen">
              <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">fullscreen</span>
            </button>
          </div>
        </div>

        {/* Row 2: Date Range, Session Filter, Jump to Date, Indicators, Drawings, Replay */}
        <div className="mdt-toolbar-row">
          <div className="mdt-filter-group">
            <select
              aria-label="Historical date range"
              className="mdt-select"
              value={rangePreset}
              onChange={(e) => setRangePreset(e.target.value as RangePreset)}
            >
              <option value="latest">Latest 300 bars</option>
              <option value="today">Today (UTC)</option>
              <option value="yesterday">Yesterday (UTC)</option>
              <option value="7d">Last 7 days</option>
              <option value="30d">Last 30 days</option>
              <option value="90d">Last 90 days</option>
              <option value="180d">Last 6 months</option>
              <option value="365d">Last year</option>
              <option value="all">All available history</option>
              <option value="custom">Custom UTC range...</option>
            </select>

            {rangePreset === "custom" && (
              <>
                <input
                  type="datetime-local"
                  aria-label="Start UTC"
                  className="mdt-input"
                  value={customStart}
                  onChange={(e) => setCustomStart(e.target.value)}
                />
                <input
                  type="datetime-local"
                  aria-label="End UTC"
                  className="mdt-input"
                  value={customEnd}
                  onChange={(e) => setCustomEnd(e.target.value)}
                />
              </>
            )}

            <select
              aria-label="Trading session filter"
              className="mdt-select"
              value={sessionFilter}
              onChange={(e) => setSessionFilter(e.target.value as SessionFilter)}
            >
              <option value="all">All Sessions</option>
              <option value="asia">Asia (00–08 UTC)</option>
              <option value="london">London (07–16 UTC)</option>
              <option value="ny">New York (12–21 UTC)</option>
            </select>

            <input
              type="datetime-local"
              aria-label="Jump to date UTC"
              className="mdt-input"
              value={jumpDateInput}
              onChange={(e) => setJumpDateInput(e.target.value)}
              title="Jump chart to UTC date/time"
            />
            <button type="button" className="ov-sma-btn" onClick={handleJumpDateSubmit}>
              Jump
            </button>
          </div>

          <div className="mdt-filter-group">
            <button
              type="button"
              className={`ov-tf-btn ${indicators.sma ? "active" : ""}`}
              onClick={() => setIndicators({ ...indicators, sma: !indicators.sma })}
              title="Toggle SMA overlay"
            >
              SMA
            </button>
            <button
              type="button"
              className={`ov-tf-btn ${indicators.ema ? "active" : ""}`}
              onClick={() => setIndicators({ ...indicators, ema: !indicators.ema })}
              title="Toggle EMA overlay"
            >
              EMA
            </button>
            <button
              type="button"
              className={`ov-tf-btn ${indicators.vwap ? "active" : ""}`}
              onClick={() => setIndicators({ ...indicators, vwap: !indicators.vwap })}
              title="Toggle VWAP overlay"
            >
              VWAP
            </button>
            <button
              type="button"
              className={`ov-tf-btn ${indicators.bb ? "active" : ""}`}
              onClick={() => setIndicators({ ...indicators, bb: !indicators.bb })}
              title="Toggle Bollinger Bands"
            >
              BB
            </button>
            <button
              type="button"
              className={`ov-tf-btn ${indicators.volume ? "active" : ""}`}
              onClick={() => setIndicators({ ...indicators, volume: !indicators.volume })}
              title="Toggle Volume histogram"
            >
              Vol
            </button>

            <button
              type="button"
              className={`ov-sma-btn ${showIndicatorsMenu ? "active" : ""}`}
              onClick={() => {
                setShowIndicatorsMenu((v) => !v);
                setShowDrawingsMenu(false);
              }}
            >
              <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">tune</span>
              <span>Settings</span>
            </button>

            <button
              type="button"
              className={`ov-sma-btn ${showDrawingsMenu ? "active" : ""}`}
              onClick={() => {
                setShowDrawingsMenu((v) => !v);
                setShowIndicatorsMenu(false);
              }}
            >
              <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">horizontal_rule</span>
              <span>Levels ({drawings.length})</span>
            </button>

            <button
              type="button"
              className={`ov-sma-btn ${replayActive ? "active" : ""}`}
              disabled={processedCandles.length < 5}
              onClick={() => {
                if (replayActive) {
                  setReplayActive(false);
                  setReplayPlaying(false);
                } else {
                  setReplayIndex(Math.min(20, processedCandles.length));
                  setReplayActive(true);
                  setReplayPlaying(false);
                }
              }}
            >
              <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">replay</span>
              <span>{replayActive ? "Exit Replay" : "Replay"}</span>
            </button>
          </div>
        </div>

        {/* Indicators Popover Bar */}
        {showIndicatorsMenu && (
          <div className="mdt-subbar">
            <span className="ov-label-sm">CALCULATED OVERLAYS:</span>
            <label className="mdt-check">
              <input
                type="checkbox"
                checked={indicators.sma}
                onChange={(e) => setIndicators({ ...indicators, sma: e.target.checked })}
              />
              SMA
              <input
                type="number"
                min={2}
                max={200}
                className="mdt-num-input"
                value={indicators.smaPeriod}
                onChange={(e) => setIndicators({ ...indicators, smaPeriod: Math.max(2, Number(e.target.value) || 20) })}
              />
            </label>
            <label className="mdt-check">
              <input
                type="checkbox"
                checked={indicators.ema}
                onChange={(e) => setIndicators({ ...indicators, ema: e.target.checked })}
              />
              EMA
              <input
                type="number"
                min={2}
                max={200}
                className="mdt-num-input"
                value={indicators.emaPeriod}
                onChange={(e) => setIndicators({ ...indicators, emaPeriod: Math.max(2, Number(e.target.value) || 50) })}
              />
            </label>
            <label className="mdt-check">
              <input
                type="checkbox"
                checked={indicators.vwap}
                onChange={(e) => setIndicators({ ...indicators, vwap: e.target.checked })}
              />
              VWAP
            </label>
            <label className="mdt-check">
              <input
                type="checkbox"
                checked={indicators.bb}
                onChange={(e) => setIndicators({ ...indicators, bb: e.target.checked })}
              />
              Bollinger ({indicators.bbPeriod}, 2)
            </label>
            <label className="mdt-check">
              <input
                type="checkbox"
                checked={indicators.volume}
                onChange={(e) => setIndicators({ ...indicators, volume: e.target.checked })}
              />
              Tick Volume
            </label>
          </div>
        )}

        {/* Horizontal Level Drawings Bar */}
        {showDrawingsMenu && (
          <div className="mdt-subbar">
            <span className="ov-label-sm">SUPPORT / RESISTANCE LINES (SAVED LOCALLY):</span>
            <input
              type="number"
              step="0.01"
              placeholder={displayCandle ? displayCandle.close.toFixed(2) : "Price"}
              className="mdt-input"
              value={newLinePrice}
              onChange={(e) => setNewLinePrice(e.target.value)}
            />
            <input
              type="text"
              placeholder="Label"
              className="mdt-input"
              value={newLineLabel}
              onChange={(e) => setNewLineLabel(e.target.value)}
            />
            <button type="button" className="ov-sma-btn active" onClick={handleAddDrawing}>
              + Add H-Line
            </button>
            {drawings.map((d) => (
              <span key={d.id} className="mdt-drawing-chip">
                {d.label}: {d.price.toFixed(2)}
                <button
                  type="button"
                  aria-label={`Remove ${d.label}`}
                  onClick={() => persistDrawings(drawings.filter((x) => x.id !== d.id))}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}

        {/* Historical Market Replay Bar */}
        {replayActive && (
          <div className="mdt-subbar mdt-replay-bar">
            <span className="ov-label-sm ov-text-gold">HISTORICAL REPLAY (READ-ONLY)</span>
            <button
              type="button"
              className="ov-tf-btn active"
              onClick={() => setReplayPlaying((p) => !p)}
            >
              {replayPlaying ? "Pause" : "Play"}
            </button>
            <button
              type="button"
              className="ov-tf-btn"
              onClick={() => setReplayIndex((i) => Math.max(1, i - 1))}
            >
              ◀ -1 Bar
            </button>
            <button
              type="button"
              className="ov-tf-btn"
              onClick={() => setReplayIndex((i) => Math.min(processedCandles.length, i + 1))}
            >
              +1 Bar ▶
            </button>
            <button
              type="button"
              className="ov-tf-btn"
              onClick={() => {
                setReplayPlaying(false);
                setReplayIndex(Math.min(20, processedCandles.length));
              }}
            >
              Reset
            </button>
            <select
              aria-label="Replay speed"
              className="mdt-select"
              value={replaySpeedMs}
              onChange={(e) => setReplaySpeedMs(Number(e.target.value))}
            >
              <option value={1000}>1x</option>
              <option value={500}>2x</option>
              <option value={200}>5x</option>
            </select>
            <span className="ov-mono-xs ov-text-secondary">
              Bar {replayIndex} / {processedCandles.length} ·{" "}
              {visibleCandles[visibleCandles.length - 1]
                ? fmtUtc(visibleCandles[visibleCandles.length - 1].timestamp)
                : "—"}
            </span>
          </div>
        )}
      </section>

      {/* C. INTERACTIVE PRO CHART + FLOATING GLASS OHLCV HUD */}
      <section className="ov-panel mdt-chart-card mdt26-chart-frame">
        <div className="mdt26-floating-hud">
          {displayCandle ? (
            <>
              <span className="mdt26-hud-time">{fmtUtc(displayCandle.timestamp)}</span>
              <span className="mdt26-hud-item">O <strong>{displayCandle.open.toFixed(2)}</strong></span>
              <span className="mdt26-hud-item">H <strong className="is-pos">{displayCandle.high.toFixed(2)}</strong></span>
              <span className="mdt26-hud-item">L <strong className="is-neg">{displayCandle.low.toFixed(2)}</strong></span>
              <span className="mdt26-hud-item">C <strong>{displayCandle.close.toFixed(2)}</strong></span>
              <span className="mdt26-hud-item">Vol <strong>{displayCandle.volume}</strong></span>
              <span
                className={`bot26-mini-pill ${
                  displayCandle.close >= displayCandle.open ? "is-ok" : "is-warn"
                }`}
                style={{ marginLeft: 0 }}
              >
                {displayCandle.close >= displayCandle.open ? "▲" : "▼"} {(displayCandle.high - displayCandle.low).toFixed(2)}
              </span>
              {indicators.sma && <span className="mdt26-legend-dot is-gold">SMA({indicators.smaPeriod})</span>}
              {indicators.ema && <span className="mdt26-legend-dot is-blue">EMA({indicators.emaPeriod})</span>}
              {indicators.vwap && <span className="mdt26-legend-dot is-purple">VWAP</span>}
              {indicators.bb && <span className="mdt26-legend-dot is-muted">BB({indicators.bbPeriod})</span>}
            </>
          ) : (
            <span className="ov-mono-xs ov-text-secondary">Hover candle to inspect OHLCV</span>
          )}
        </div>

        {loading && <p className="ov-chart-message" role="status">Loading stored historical candles...</p>}
        {!loading && error && <p className="ov-chart-message ov-text-negative" role="status">{error}</p>}
        {!loading && !error && visibleCandles.length === 0 && (
          <div className="mdt-empty-state">
            <p className="ov-chart-message">
              No completed candles match the selected timeframe, source, or date/session filter.
              {isWeekendClosed ? " (Gold market is closed on weekends — switch to Latest 300 bars or Last 7 days.)" : ""}
            </p>
            <div className="mdt-empty-actions">
              <button
                type="button"
                className="mdt-analyze-btn"
                onClick={() => {
                  playUiClick(soundEnabled);
                  setRangePreset("latest");
                  setSessionFilter("all");
                }}
              >
                Load Latest 300 Bars
              </button>
              <button
                type="button"
                className="ov-tf-btn"
                onClick={() => {
                  playUiClick(soundEnabled);
                  setRangePreset("7d");
                  setSessionFilter("all");
                }}
              >
                Last 7 Days
              </button>
            </div>
          </div>
        )}
        {!loading && !error && visibleCandles.length > 0 && (
          <div ref={chartContainerRef} className="mdt-chart-canvas" />
        )}
      </section>

      {/* C2. ORGANIZED 3-TAB INSTITUTIONAL DESK (Analysis · Stats & Quality · Candles) */}
      <section className="ov26-glass-card mdt26-desk-shell" aria-label="Market analytics desk">
        <div className="mdt26-desk-bar">
          <div className="cs-subnav" role="tablist" aria-label="Terminal analytics views">
            <button
              type="button"
              role="tab"
              aria-selected={deskTab === "analysis"}
              className={`cs-subnav-btn ${deskTab === "analysis" ? "is-active" : ""}`}
              onClick={() => {
                setDeskTab("analysis");
                setShowAnalysisPanel(true);
              }}
            >
              Analysis
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={deskTab === "stats"}
              className={`cs-subnav-btn ${deskTab === "stats" ? "is-active" : ""}`}
              onClick={() => setDeskTab("stats")}
            >
              Stats &amp; Quality
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={deskTab === "candles"}
              className={`cs-subnav-btn ${deskTab === "candles" ? "is-active" : ""}`}
              onClick={() => setDeskTab("candles")}
            >
              Candles ({filteredTableCandles.length})
            </button>
          </div>

          {analysis && (
            <div className="mdt26-desk-meta">
              <span
                className={`mdt-bias-badge ${
                  analysis.bias === "Bullish"
                    ? "is-bull"
                    : analysis.bias === "Bearish"
                      ? "is-bear"
                      : "is-neutral"
                }`}
              >
                {analysis.bias.toUpperCase()} {analysis.score > 0 ? "+" : ""}{analysis.score}
              </span>
              <button
                type="button"
                className="ov-sma-btn active"
                onClick={handlePlotSupportResistance}
                title="Plot Support (S1), Pivot, and Resistance (R1) on chart"
              >
                Plot S/R
              </button>
            </div>
          )}
        </div>

      {deskTab === "analysis" && showAnalysisPanel && analysis && (
        <div className="mdt26-desk-body" aria-label="Technical Indicators Summary">
          {/* Bias Gauge Meter */}
          <div className="mdt-bias-meter">
            <div className="mdt-bias-scale">
              <span className="ov-mono-xs ov-text-negative">Bearish (-100)</span>
              <span className="ov-mono-xs ov-text-secondary">Neutral</span>
              <span className="ov-mono-xs ov-text-positive">Bullish (+100)</span>
            </div>
            <div className="mdt-bias-track">
              <div
                className="mdt-bias-marker"
                style={{ left: `${((analysis.score + 100) / 200) * 100}%` }}
              />
            </div>
          </div>

          {/* Key Technical Readouts + Pivot Support/Resistance */}
          <div className="mdt-analysis-grid">
            <div className="mdt-analysis-box">
              <span className="ov-label-sm">TREND</span>
              <strong
                className={
                  analysis.trendRegime === "Uptrend"
                    ? "ov-text-positive"
                    : analysis.trendRegime === "Downtrend"
                      ? "ov-text-negative"
                      : "ov-text-gold"
                }
              >
                {analysis.trendRegime}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                EMA20 {analysis.ema20 ? analysis.ema20.toFixed(2) : "—"} · EMA50 {analysis.ema50 ? analysis.ema50.toFixed(2) : "—"}
              </span>
            </div>

            <div className="mdt-analysis-box">
              <span className="ov-label-sm">MOMENTUM</span>
              <strong className="ov-text-primary">
                RSI {analysis.rsi14 !== null ? analysis.rsi14.toFixed(1) : "—"} · {analysis.rsiState}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                MACD {analysis.macdHistogram !== null ? `${analysis.macdHistogram >= 0 ? "+" : ""}${analysis.macdHistogram.toFixed(2)}` : "—"}
              </span>
            </div>

            <div className="mdt-analysis-box">
              <span className="ov-label-sm">VOLATILITY</span>
              <strong className="ov-text-gold">
                {analysis.volatilityRegime} · {analysis.atr14 !== null ? `${analysis.atr14.toFixed(2)}` : "—"}
              </strong>
              <span className="ov-mono-xs ov-text-secondary">
                {analysis.atrPct !== null ? `${analysis.atrPct.toFixed(3)}% ATR` : "—"}
              </span>
            </div>

            <div className="mdt-analysis-box">
              <span className="ov-label-sm">KEY PIVOTS</span>
              <div className="mdt-sr-pills">
                <span className="mdt-sr-chip is-res">R1 {analysis.resistance1.toFixed(2)}</span>
                <span className="mdt-sr-chip is-piv">P {analysis.pivot.toFixed(2)}</span>
                <span className="mdt-sr-chip is-sup">S1 {analysis.support1.toFixed(2)}</span>
              </div>
              <span className="ov-mono-xs ov-text-secondary">
                R2 {analysis.resistance2.toFixed(2)} · S2 {analysis.support2.toFixed(2)}
              </span>
            </div>
          </div>

          <div className="mdt-signal-strip">
            {analysis.signals.map((sig) => (
              <span
                key={sig.label}
                className={`mdt-signal-chip ${
                  sig.tone === "positive"
                    ? "is-bull"
                    : sig.tone === "negative"
                      ? "is-bear"
                      : "is-neutral"
                }`}
              >
                <span>{sig.label}:</span>
                <strong>{sig.value}</strong>
              </span>
            ))}
          </div>
        </div>
      )}

      {/* D. STATS & INTEGRITY TAB */}
      {deskTab === "stats" && (
      <div className="mdt-info-grid">
        <article className="ov-panel">
          <header className="ov-panel-header">
            <div className="ov-title-row">
              <img src="/risk-shield-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
              <h2 className="ov-panel-title">Data Quality</h2>
              <span className="ov-badge-muted">
                {integrity.missingIntervals > 0 || integrity.invalidOhlc > 0 ? "GAPS" : "VERIFIED"}
              </span>
            </div>
          </header>

          {(integrity.missingIntervals > 0 || integrity.invalidOhlc > 0) && (
            <p className="mdt-warning-box" role="status">
              {integrity.missingIntervals} missing intervals · {integrity.invalidOhlc} invalid OHLC.
            </p>
          )}

          <div className="ov-divider-list">
            <div className="ov-list-row">
              <span className="ov-body-md ov-text-secondary">Earliest</span>
              <span className="ov-mono-xs ov-text-primary">{fmtUtc(integrity.earliest)}</span>
            </div>
            <div className="ov-list-row">
              <span className="ov-body-md ov-text-secondary">Latest</span>
              <span className="ov-mono-xs ov-text-primary">{fmtUtc(integrity.latest)}</span>
            </div>
            <div className="ov-list-row">
              <span className="ov-body-md ov-text-secondary">Loaded / Stored</span>
              <span className="ov-mono-sm ov-text-positive">
                {integrity.loadedCount} / {activeSourceMeta?.candle_count ?? 0}
              </span>
            </div>
            <div className="ov-list-row">
              <span className="ov-body-md ov-text-secondary">Missing Intervals</span>
              <span className={`ov-mono-sm ${integrity.missingIntervals > 0 ? "ov-text-warning" : "ov-text-positive"}`}>
                {integrity.missingIntervals}
              </span>
            </div>
          </div>
        </article>

        <article className="ov-panel">
          <header className="ov-panel-header">
            <div className="ov-title-row">
              <img src="/gold-bars-3d.jpg" alt="" className="ov26-head-3d-thumb" aria-hidden="true" />
              <h2 className="ov-panel-title">Market Stats</h2>
              <span className="ov-badge-muted">N = {stats?.sampleSize ?? 0}</span>
            </div>
          </header>

          {!stats ? (
            <p className="ov-empty-msg">No candles loaded.</p>
          ) : (
            <div className="ov-divider-list">
              <div className="ov-list-row">
                <span className="ov-body-md ov-text-secondary">Avg / Max Range</span>
                <span className="ov-mono-sm ov-text-primary">
                  {stats.avgRange.toFixed(2)} / {stats.maxRange.toFixed(2)} pts
                </span>
              </div>
              <div className="ov-list-row">
                <span className="ov-body-md ov-text-secondary">Bull / Bear</span>
                <span className="ov-mono-sm ov-text-primary">
                  <span className="ov-text-positive">{stats.bullishCount}</span> /{" "}
                  <span className="ov-text-negative">{stats.bearishCount}</span> ({stats.bullishPct.toFixed(1)}%)
                </span>
              </div>
              <div className="cs-wl-bar" style={{ margin: "6px 0" }}>
                <div className="cs-wl-bar-win" style={{ width: `${stats.bullishPct}%` }} />
              </div>
              <div className="ov-list-row">
                <span className="ov-body-md ov-text-secondary">Volatility (σ)</span>
                <span className="ov-mono-sm ov-text-primary">{stats.volatilityPct.toFixed(3)}%</span>
              </div>
              <div className="ov-list-row">
                <span className="ov-body-md ov-text-secondary">RSI(14) / ATR(14)</span>
                <span className="ov-mono-sm ov-text-gold">
                  {stats.rsi14 !== null ? stats.rsi14.toFixed(1) : "—"} /{" "}
                  {stats.atr14 !== null ? stats.atr14.toFixed(2) : "—"}
                </span>
              </div>
            </div>
          )}
        </article>
      </div>
      )}

      {/* E. CANDLES TAB */}
      {deskTab === "candles" && (
      <div className="mdt26-desk-body">
        <div className="mdt26-candles-head">
          <input
            type="search"
            aria-label="Filter candles by UTC timestamp"
            placeholder="Filter UTC date/time..."
            className="mdt-input"
            value={tableSearch}
            onChange={(e) => {
              setTableSearch(e.target.value);
              setTablePage(1);
            }}
          />
          <div className="mdt-filter-group">
            <span className="ov-mono-xs ov-text-secondary">
              {tablePage} / {totalPages}
            </span>
            <button
              type="button"
              className="ov-tf-btn"
              disabled={tablePage <= 1}
              onClick={() => setTablePage((p) => Math.max(1, p - 1))}
            >
              Prev
            </button>
            <button
              type="button"
              className="ov-tf-btn"
              disabled={tablePage >= totalPages}
              onClick={() => setTablePage((p) => Math.min(totalPages, p + 1))}
            >
              Next
            </button>
          </div>
        </div>

        {pagedCandles.length === 0 ? (
          <p className="ov-empty-msg">No candles to display.</p>
        ) : (
          <div className="mdt-table-wrap">
            <table className="mdt-table">
              <thead>
                <tr>
                  <th>UTC Time</th>
                  <th>Open</th>
                  <th>High</th>
                  <th>Low</th>
                  <th>Close</th>
                  <th>Range</th>
                  <th>Vol</th>
                  <th>Src</th>
                </tr>
              </thead>
              <tbody>
                {pagedCandles.map((c) => {
                  const up = c.close >= c.open;
                  return (
                    <tr
                      key={`${c.id}-${c.timeSec}`}
                      className="mdt-table-row"
                      onClick={() => jumpToTimestamp(c.timeSec)}
                      title="Click to jump chart to this candle"
                    >
                      <td className="ov-mono-xs">{fmtUtc(c.timestamp)}</td>
                      <td className="ov-mono-xs">{c.open.toFixed(2)}</td>
                      <td className="ov-mono-xs">{c.high.toFixed(2)}</td>
                      <td className="ov-mono-xs">{c.low.toFixed(2)}</td>
                      <td className={`ov-mono-xs ${up ? "ov-text-positive" : "ov-text-negative"}`}>
                        {c.close.toFixed(2)}
                      </td>
                      <td className="ov-mono-xs">{(c.high - c.low).toFixed(2)}</td>
                      <td className="ov-mono-xs">{c.volume}</td>
                      <td className="ov-mono-xs ov-text-secondary">{c.source}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}
      </section>
    </div>
  );
}
