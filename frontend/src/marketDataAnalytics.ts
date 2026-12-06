/**
 * Pure quantitative analytics, timeframe aggregation, technical indicators,
 * data integrity checks, market statistics, and CSV export helpers.
 * All calculations operate exclusively on real stored market candles.
 */

export type StoredCandle = {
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

export type NormalizedCandle = {
  id: number;
  timeSec: number;
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
};

export type TimeframeSpec = {
  id: string;
  label: string;
  group: "Minutes" | "Hours" | "Longer";
  nativeValue: "1m" | "5m" | "15m" | "30m" | "1h" | "4h" | "1d";
  kind: "native" | "aggregated";
  intervalSeconds: number;
};

export const TIMEFRAME_SPECS: TimeframeSpec[] = [
  { id: "1m", label: "M1", group: "Minutes", nativeValue: "1m", kind: "native", intervalSeconds: 60 },
  { id: "2m", label: "M2", group: "Minutes", nativeValue: "1m", kind: "aggregated", intervalSeconds: 120 },
  { id: "3m", label: "M3", group: "Minutes", nativeValue: "1m", kind: "aggregated", intervalSeconds: 180 },
  { id: "5m", label: "M5", group: "Minutes", nativeValue: "5m", kind: "native", intervalSeconds: 300 },
  { id: "10m", label: "M10", group: "Minutes", nativeValue: "5m", kind: "aggregated", intervalSeconds: 600 },
  { id: "15m", label: "M15", group: "Minutes", nativeValue: "15m", kind: "native", intervalSeconds: 900 },
  { id: "30m", label: "M30", group: "Minutes", nativeValue: "30m", kind: "native", intervalSeconds: 1800 },
  { id: "1h", label: "H1", group: "Hours", nativeValue: "1h", kind: "native", intervalSeconds: 3600 },
  { id: "2h", label: "H2", group: "Hours", nativeValue: "1h", kind: "aggregated", intervalSeconds: 7200 },
  { id: "4h", label: "H4", group: "Hours", nativeValue: "4h", kind: "native", intervalSeconds: 14400 },
  { id: "8h", label: "H8", group: "Hours", nativeValue: "4h", kind: "aggregated", intervalSeconds: 28800 },
  { id: "12h", label: "H12", group: "Hours", nativeValue: "4h", kind: "aggregated", intervalSeconds: 43200 },
  { id: "1d", label: "D1", group: "Longer", nativeValue: "1d", kind: "native", intervalSeconds: 86400 },
  { id: "1w", label: "W1", group: "Longer", nativeValue: "1d", kind: "aggregated", intervalSeconds: 604800 },
  { id: "1M", label: "MN1", group: "Longer", nativeValue: "1d", kind: "aggregated", intervalSeconds: 2592000 },
];

export type SessionFilter = "all" | "asia" | "london" | "ny";

export function normalizeCandles(raw: StoredCandle[]): NormalizedCandle[] {
  const out: NormalizedCandle[] = [];
  for (const c of raw) {
    const ms = Date.parse(c.timestamp);
    const open = Number(c.open);
    const high = Number(c.high);
    const low = Number(c.low);
    const close = Number(c.close);
    const volume = Number(c.volume);
    if (
      !Number.isFinite(ms) ||
      !Number.isFinite(open) ||
      !Number.isFinite(high) ||
      !Number.isFinite(low) ||
      !Number.isFinite(close) ||
      !Number.isFinite(volume)
    ) {
      continue;
    }
    out.push({
      id: c.id,
      timeSec: Math.floor(ms / 1000),
      timestamp: c.timestamp,
      open,
      high,
      low,
      close,
      volume,
      source: c.source,
    });
  }
  out.sort((a, b) => a.timeSec - b.timeSec);
  return out;
}

/**
 * Aggregate native candles into a larger timeframe bucket.
 * Preserves OHLC rules, sums volume, never fabricates missing periods.
 */
export function aggregateCandles(
  candles: NormalizedCandle[],
  spec: TimeframeSpec,
): NormalizedCandle[] {
  if (spec.kind === "native" || candles.length === 0) return candles;

  // XAUUSD trading days roll over at 21:00 UTC (summer) / 22:00 UTC (winter),
  // so broker D1 bars opening at >= 21:00 UTC belong to the following trading day.
  const TRADING_SESSION_SHIFT_SEC = 3 * 3600;

  const bucketKey = (timeSec: number): number => {
    if (spec.id === "1M") {
      const d = new Date((timeSec + TRADING_SESSION_SHIFT_SEC) * 1000);
      return Math.floor(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000);
    }
    if (spec.id === "1w") {
      const d = new Date((timeSec + TRADING_SESSION_SHIFT_SEC) * 1000);
      const day = d.getUTCDay();
      const diff = (day + 6) % 7; // Monday = 0
      return Math.floor(
        Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() - diff) / 1000,
      );
    }
    return Math.floor(timeSec / spec.intervalSeconds) * spec.intervalSeconds;
  };

  const map = new Map<number, NormalizedCandle>();
  for (const c of candles) {
    const key = bucketKey(c.timeSec);
    const existing = map.get(key);
    if (!existing) {
      map.set(key, {
        ...c,
        timeSec: key,
        timestamp: new Date(key * 1000).toISOString(),
      });
    } else {
      existing.high = Math.max(existing.high, c.high);
      existing.low = Math.min(existing.low, c.low);
      existing.close = c.close;
      existing.volume += c.volume;
    }
  }
  return Array.from(map.values()).sort((a, b) => a.timeSec - b.timeSec);
}

export function filterBySession(
  candles: NormalizedCandle[],
  session: SessionFilter,
): NormalizedCandle[] {
  if (session === "all") return candles;
  return candles.filter((c) => {
    const hour = new Date(c.timeSec * 1000).getUTCHours();
    if (session === "asia") return hour >= 0 && hour < 8;
    if (session === "london") return hour >= 7 && hour < 16;
    return hour >= 12 && hour < 21; // NY
  });
}

// =========================================================================
// TECHNICAL INDICATORS (purely computed from real candles)
// =========================================================================

export type LinePoint = { time: number; value: number };

export function computeSMA(candles: NormalizedCandle[], period: number): LinePoint[] {
  if (period < 1 || candles.length < period) return [];
  const res: LinePoint[] = [];
  let sum = 0;
  for (let i = 0; i < candles.length; i += 1) {
    sum += candles[i].close;
    if (i >= period) sum -= candles[i - period].close;
    if (i >= period - 1) {
      res.push({ time: candles[i].timeSec, value: sum / period });
    }
  }
  return res;
}

export function computeEMA(candles: NormalizedCandle[], period: number): LinePoint[] {
  if (period < 1 || candles.length < period) return [];
  const k = 2 / (period + 1);
  let ema = candles.slice(0, period).reduce((acc, c) => acc + c.close, 0) / period;
  const res: LinePoint[] = [{ time: candles[period - 1].timeSec, value: ema }];
  for (let i = period; i < candles.length; i += 1) {
    ema = candles[i].close * k + ema * (1 - k);
    res.push({ time: candles[i].timeSec, value: ema });
  }
  return res;
}

export function computeVWAP(candles: NormalizedCandle[]): LinePoint[] {
  const res: LinePoint[] = [];
  let cumPV = 0;
  let cumV = 0;
  for (const c of candles) {
    const typical = (c.high + c.low + c.close) / 3;
    const vol = c.volume > 0 ? c.volume : 1;
    cumPV += typical * vol;
    cumV += vol;
    res.push({ time: c.timeSec, value: cumPV / cumV });
  }
  return res;
}

export function computeBollinger(
  candles: NormalizedCandle[],
  period = 20,
  mult = 2,
): { upper: LinePoint[]; middle: LinePoint[]; lower: LinePoint[] } {
  if (period < 2 || candles.length < period) return { upper: [], middle: [], lower: [] };
  const upper: LinePoint[] = [];
  const middle: LinePoint[] = [];
  const lower: LinePoint[] = [];
  for (let i = period - 1; i < candles.length; i += 1) {
    let sum = 0;
    for (let j = i - period + 1; j <= i; j += 1) sum += candles[j].close;
    const mean = sum / period;
    let sq = 0;
    for (let j = i - period + 1; j <= i; j += 1) {
      const diff = candles[j].close - mean;
      sq += diff * diff;
    }
    const sd = Math.sqrt(sq / period);
    const t = candles[i].timeSec;
    upper.push({ time: t, value: mean + mult * sd });
    middle.push({ time: t, value: mean });
    lower.push({ time: t, value: mean - mult * sd });
  }
  return { upper, middle, lower };
}

export function computeRSI(candles: NormalizedCandle[], period = 14): number | null {
  if (candles.length <= period) return null;
  let gains = 0;
  let losses = 0;
  for (let i = 1; i <= period; i += 1) {
    const delta = candles[i].close - candles[i - 1].close;
    if (delta >= 0) gains += delta;
    else losses -= delta;
  }
  let avgGain = gains / period;
  let avgLoss = losses / period;
  for (let i = period + 1; i < candles.length; i += 1) {
    const delta = candles[i].close - candles[i - 1].close;
    const g = delta > 0 ? delta : 0;
    const l = delta < 0 ? -delta : 0;
    avgGain = (avgGain * (period - 1) + g) / period;
    avgLoss = (avgLoss * (period - 1) + l) / period;
  }
  if (avgLoss === 0) return 100;
  const rs = avgGain / avgLoss;
  return 100 - 100 / (1 + rs);
}

export function computeATR(candles: NormalizedCandle[], period = 14): number | null {
  if (candles.length <= period) return null;
  const trs: number[] = [];
  for (let i = 1; i < candles.length; i += 1) {
    const cur = candles[i];
    const prevClose = candles[i - 1].close;
    trs.push(
      Math.max(
        cur.high - cur.low,
        Math.abs(cur.high - prevClose),
        Math.abs(cur.low - prevClose),
      ),
    );
  }
  let atr = trs.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < trs.length; i += 1) {
    atr = (atr * (period - 1) + trs[i]) / period;
  }
  return atr;
}

// =========================================================================
// DATA INTEGRITY & MARKET STATISTICS
// =========================================================================

export type DataIntegrityReport = {
  earliest: string | null;
  latest: string | null;
  loadedCount: number;
  missingIntervals: number;
  duplicateTimestamps: number;
  invalidOhlc: number;
  outOfOrder: number;
};

export function analyzeDataIntegrity(
  candles: NormalizedCandle[],
  intervalSeconds: number,
): DataIntegrityReport {
  if (candles.length === 0) {
    return {
      earliest: null,
      latest: null,
      loadedCount: 0,
      missingIntervals: 0,
      duplicateTimestamps: 0,
      invalidOhlc: 0,
      outOfOrder: 0,
    };
  }

  let missingIntervals = 0;
  let duplicateTimestamps = 0;
  let invalidOhlc = 0;
  let outOfOrder = 0;

  for (let i = 0; i < candles.length; i += 1) {
    const c = candles[i];
    if (
      c.open <= 0 ||
      c.high < Math.max(c.open, c.close, c.low) ||
      c.low > Math.min(c.open, c.close, c.high)
    ) {
      invalidOhlc += 1;
    }
    if (i > 0) {
      const diff = c.timeSec - candles[i - 1].timeSec;
      if (diff === 0) duplicateTimestamps += 1;
      else if (diff < 0) outOfOrder += 1;
      else if (intervalSeconds > 0 && diff > intervalSeconds) {
        missingIntervals += Math.floor(diff / intervalSeconds) - 1;
      }
    }
  }

  return {
    earliest: candles[0].timestamp,
    latest: candles[candles.length - 1].timestamp,
    loadedCount: candles.length,
    missingIntervals,
    duplicateTimestamps,
    invalidOhlc,
    outOfOrder,
  };
}

export type MarketStatistics = {
  sampleSize: number;
  avgRange: number;
  maxRange: number;
  bullishCount: number;
  bearishCount: number;
  bullishPct: number;
  periodChange: number;
  periodChangePct: number;
  volatilityPct: number;
  avgVolume: number;
  rsi14: number | null;
  atr14: number | null;
};

export function computeMarketStats(candles: NormalizedCandle[]): MarketStatistics | null {
  if (candles.length === 0) return null;
  let sumRange = 0;
  let maxRange = 0;
  let bullishCount = 0;
  let sumVol = 0;
  const returns: number[] = [];

  for (let i = 0; i < candles.length; i += 1) {
    const c = candles[i];
    const r = c.high - c.low;
    sumRange += r;
    if (r > maxRange) maxRange = r;
    if (c.close >= c.open) bullishCount += 1;
    sumVol += c.volume;
    if (i > 0 && candles[i - 1].close > 0) {
      returns.push((c.close - candles[i - 1].close) / candles[i - 1].close);
    }
  }

  const first = candles[0];
  const last = candles[candles.length - 1];
  const periodChange = last.close - first.open;
  const periodChangePct = first.open > 0 ? (periodChange / first.open) * 100 : 0;

  let volatilityPct = 0;
  if (returns.length > 1) {
    const mean = returns.reduce((a, b) => a + b, 0) / returns.length;
    const variance =
      returns.reduce((acc, r) => acc + (r - mean) * (r - mean), 0) /
      (returns.length - 1);
    volatilityPct = Math.sqrt(variance) * 100;
  }

  return {
    sampleSize: candles.length,
    avgRange: sumRange / candles.length,
    maxRange,
    bullishCount,
    bearishCount: candles.length - bullishCount,
    bullishPct: (bullishCount / candles.length) * 100,
    periodChange,
    periodChangePct,
    volatilityPct,
    avgVolume: sumVol / candles.length,
    rsi14: computeRSI(candles, 14),
    atr14: computeATR(candles, 14),
  };
}

export function buildCandlesCsv(
  candles: NormalizedCandle[],
  instrument: string,
  timeframe: string,
): string {
  const header = "instrument,timeframe,timestamp_utc,open,high,low,close,tick_volume,source";
  const rows = candles.map(
    (c) =>
      `${instrument},${timeframe},${c.timestamp},${c.open.toFixed(5)},${c.high.toFixed(5)},${c.low.toFixed(5)},${c.close.toFixed(5)},${c.volume},${c.source}`,
  );
  return [header, ...rows].join("\n");
}


export type MarketAnalysisReport = {
  bias: "Bullish" | "Bearish" | "Neutral";
  score: number; // -100 to +100
  trendRegime: "Uptrend" | "Downtrend" | "Range-Bound";
  volatilityRegime: "Low" | "Normal" | "Elevated";
  rsi14: number | null;
  rsiState: "Overbought" | "Oversold" | "Neutral" | "N/A";
  macdLine: number | null;
  macdSignal: number | null;
  macdHistogram: number | null;
  ema20: number | null;
  ema50: number | null;
  atr14: number | null;
  atrPct: number | null;
  latestClose: number;
  pivot: number;
  resistance1: number;
  resistance2: number;
  support1: number;
  support2: number;
  summary: string;
  signals: Array<{ label: string; value: string; tone: "positive" | "negative" | "neutral" }>;
};

export function analyzeMarket(candles: NormalizedCandle[]): MarketAnalysisReport | null {
  if (candles.length < 5) return null;

  const last = candles[candles.length - 1];
  const latestClose = last.close;
  const rsi14 = computeRSI(candles, 14);
  const atr14 = computeATR(candles, 14);
  const atrPct = atr14 !== null && latestClose > 0 ? (atr14 / latestClose) * 100 : null;

  const ema12Arr = computeEMA(candles, 12);
  const ema20Arr = computeEMA(candles, 20);
  const ema26Arr = computeEMA(candles, 26);
  const ema50Arr = computeEMA(candles, 50);

  const ema20 = ema20Arr.length > 0 ? ema20Arr[ema20Arr.length - 1].value : null;
  const ema50 = ema50Arr.length > 0 ? ema50Arr[ema50Arr.length - 1].value : null;

  // Compute MACD (12, 26, 9) from aligned EMA12 and EMA26
  const ema12Map = new Map<number, number>(ema12Arr.map((p) => [p.time, p.value]));
  const macdSeries: number[] = [];
  for (const p of ema26Arr) {
    const fast = ema12Map.get(p.time);
    if (fast !== undefined) {
      macdSeries.push(fast - p.value);
    }
  }

  let macdLine: number | null = null;
  let macdSignal: number | null = null;
  let macdHistogram: number | null = null;
  if (macdSeries.length > 0) {
    macdLine = macdSeries[macdSeries.length - 1];
    if (macdSeries.length >= 9) {
      const k = 2 / (9 + 1);
      let sig = macdSeries.slice(0, 9).reduce((a, b) => a + b, 0) / 9;
      for (let i = 9; i < macdSeries.length; i += 1) {
        sig = macdSeries[i] * k + sig * (1 - k);
      }
      macdSignal = sig;
      macdHistogram = macdLine - sig;
    }
  }

  // Classic pivot + support/resistance from the recent lookback window (up to 48 bars)
  const lookback = candles.slice(-Math.min(48, candles.length));
  const highMax = Math.max(...lookback.map((c) => c.high));
  const lowMin = Math.min(...lookback.map((c) => c.low));
  const pivot = (highMax + lowMin + latestClose) / 3;
  const range = Math.max(highMax - lowMin, 0.01);
  const resistance1 = 2 * pivot - lowMin;
  const support1 = 2 * pivot - highMax;
  const resistance2 = pivot + range;
  const support2 = pivot - range;

  // Composite technical score (-100 to +100)
  let score = 0;
  const signals: MarketAnalysisReport["signals"] = [];

  if (ema20 !== null) {
    if (latestClose > ema20) {
      score += 20;
      signals.push({ label: "Price vs EMA(20)", value: "Above (+20)", tone: "positive" });
    } else {
      score -= 20;
      signals.push({ label: "Price vs EMA(20)", value: "Below (-20)", tone: "negative" });
    }
  }

  if (ema20 !== null && ema50 !== null) {
    if (ema20 > ema50) {
      score += 25;
      signals.push({ label: "EMA(20/50) Cross", value: "Bullish (+25)", tone: "positive" });
    } else {
      score -= 25;
      signals.push({ label: "EMA(20/50) Cross", value: "Bearish (-25)", tone: "negative" });
    }
  }

  let rsiState: MarketAnalysisReport["rsiState"] = "N/A";
  if (rsi14 !== null) {
    if (rsi14 >= 70) {
      rsiState = "Overbought";
      score -= 15;
      signals.push({ label: "RSI(14)", value: `${rsi14.toFixed(1)} Overbought`, tone: "negative" });
    } else if (rsi14 <= 30) {
      rsiState = "Oversold";
      score += 15;
      signals.push({ label: "RSI(14)", value: `${rsi14.toFixed(1)} Oversold`, tone: "positive" });
    } else if (rsi14 >= 55) {
      rsiState = "Neutral";
      score += 15;
      signals.push({ label: "RSI(14)", value: `${rsi14.toFixed(1)} Bullish Mom.`, tone: "positive" });
    } else if (rsi14 <= 45) {
      rsiState = "Neutral";
      score -= 15;
      signals.push({ label: "RSI(14)", value: `${rsi14.toFixed(1)} Bearish Mom.`, tone: "negative" });
    } else {
      rsiState = "Neutral";
      signals.push({ label: "RSI(14)", value: `${rsi14.toFixed(1)} Balanced`, tone: "neutral" });
    }
  }

  if (macdHistogram !== null) {
    if (macdHistogram > 0) {
      score += 20;
      signals.push({ label: "MACD Histogram", value: `+${macdHistogram.toFixed(2)} Bullish`, tone: "positive" });
    } else if (macdHistogram < 0) {
      score -= 20;
      signals.push({ label: "MACD Histogram", value: `${macdHistogram.toFixed(2)} Bearish`, tone: "negative" });
    } else {
      signals.push({ label: "MACD Histogram", value: "Flat (0.00)", tone: "neutral" });
    }
  }

  // Recent 5-bar price momentum
  const momAnchor = candles[Math.max(0, candles.length - 6)].close;
  const momDelta = latestClose - momAnchor;
  if (momDelta > 0) {
    score += 15;
    signals.push({ label: "5-Bar Momentum", value: `+${momDelta.toFixed(2)} pts`, tone: "positive" });
  } else if (momDelta < 0) {
    score -= 15;
    signals.push({ label: "5-Bar Momentum", value: `${momDelta.toFixed(2)} pts`, tone: "negative" });
  }

  score = Math.max(-100, Math.min(100, score));
  const bias: MarketAnalysisReport["bias"] =
    score >= 20 ? "Bullish" : score <= -20 ? "Bearish" : "Neutral";
  const trendRegime: MarketAnalysisReport["trendRegime"] =
    ema20 !== null && ema50 !== null
      ? Math.abs(ema20 - ema50) / latestClose < 0.0005
        ? "Range-Bound"
        : ema20 > ema50
          ? "Uptrend"
          : "Downtrend"
      : bias === "Bullish"
        ? "Uptrend"
        : bias === "Bearish"
          ? "Downtrend"
          : "Range-Bound";

  const volatilityRegime: MarketAnalysisReport["volatilityRegime"] =
    atrPct === null
      ? "Normal"
      : atrPct >= 0.35
        ? "Elevated"
        : atrPct <= 0.1
          ? "Low"
          : "Normal";

  const summary =
    `XAUUSD structure reads ${bias.toLowerCase()} (${score > 0 ? "+" : ""}${score}/100) in a ${trendRegime.toLowerCase()} with ${volatilityRegime.toLowerCase()} volatility. ` +
    `Nearest support S1 sits at $${support1.toFixed(2)} and resistance R1 at $${resistance1.toFixed(2)}.`;

  return {
    bias,
    score,
    trendRegime,
    volatilityRegime,
    rsi14,
    rsiState,
    macdLine,
    macdSignal,
    macdHistogram,
    ema20,
    ema50,
    atr14,
    atrPct,
    latestClose,
    pivot,
    resistance1,
    resistance2,
    support1,
    support2,
    summary,
    signals,
  };
}
