import { describe, expect, it } from "vitest";
import {
  TIMEFRAME_SPECS,
  aggregateCandles,
  analyzeDataIntegrity,
  analyzeMarket,
  buildCandlesCsv,
  computeATR,
  computeBollinger,
  computeEMA,
  computeMarketStats,
  computeRSI,
  computeSMA,
  computeVWAP,
  filterBySession,
  normalizeCandles,
  type StoredCandle,
} from "./marketDataAnalytics";

function makeCandles(count: number, startSec = 1700000000, stepSec = 300): StoredCandle[] {
  return Array.from({ length: count }, (_, i) => {
    const open = 2600 + i * 0.5;
    const close = open + (i % 3 === 0 ? -0.4 : 0.8);
    const high = Math.max(open, close) + 0.6;
    const low = Math.min(open, close) - 0.5;
    return {
      id: i + 1,
      instrument: "XAUUSD",
      timeframe: "5m",
      timestamp: new Date((startSec + i * stepSec) * 1000).toISOString(),
      open: open.toFixed(2),
      high: high.toFixed(2),
      low: low.toFixed(2),
      close: close.toFixed(2),
      volume: String(100 + i * 5),
      source: "mt5",
      is_complete: true,
    };
  });
}

describe("marketDataAnalytics", () => {
  it("aggregates M5 candles into M10 preserving OHLCV without fabricating gaps", () => {
    const raw = normalizeCandles(makeCandles(4, 1700000100, 300));
    const m10 = TIMEFRAME_SPECS.find((t) => t.id === "10m")!;
    const agg = aggregateCandles(raw, m10);
    expect(agg.length).toBeGreaterThan(0);
    expect(agg.length).toBeLessThan(raw.length);
    const totalVolRaw = raw.reduce((s, c) => s + c.volume, 0);
    const totalVolAgg = agg.reduce((s, c) => s + c.volume, 0);
    expect(totalVolAgg).toBe(totalVolRaw);
  });

  it("computes SMA, EMA, VWAP, Bollinger, RSI, ATR from real candles", () => {
    const candles = normalizeCandles(makeCandles(30));
    expect(computeSMA(candles, 10).length).toBe(21);
    expect(computeEMA(candles, 10).length).toBe(21);
    expect(computeVWAP(candles).length).toBe(30);
    const bb = computeBollinger(candles, 20, 2);
    expect(bb.upper.length).toBe(11);
    expect(bb.upper[0].value).toBeGreaterThan(bb.lower[0].value);
    const rsi = computeRSI(candles, 14);
    expect(rsi).not.toBeNull();
    expect(rsi!).toBeGreaterThanOrEqual(0);
    expect(rsi!).toBeLessThanOrEqual(100);
    const atr = computeATR(candles, 14);
    expect(atr).not.toBeNull();
    expect(atr!).toBeGreaterThan(0);
  });

  it("detects missing intervals in data integrity report", () => {
    const candles = normalizeCandles(makeCandles(5, 1700000000, 300));
    // Remove index 2 to create a 1-bar gap
    const gapped = candles.filter((_, i) => i !== 2);
    const report = analyzeDataIntegrity(gapped, 300);
    expect(report.loadedCount).toBe(4);
    expect(report.missingIntervals).toBe(1);
    expect(report.duplicateTimestamps).toBe(0);
    expect(report.invalidOhlc).toBe(0);
  });

  it("computes market stats, session filter, and CSV export", () => {
    const candles = normalizeCandles(makeCandles(20));
    const stats = computeMarketStats(candles)!;
    expect(stats.sampleSize).toBe(20);
    expect(stats.bullishCount + stats.bearishCount).toBe(20);
    expect(filterBySession(candles, "all").length).toBe(20);
    const csv = buildCandlesCsv(candles.slice(0, 2), "XAUUSD", "M5");
    expect(csv.split("\n").length).toBe(3);
    expect(csv).toContain("instrument,timeframe,timestamp_utc");
  });

  it("buckets D1 bars opening at 21:00Z (summer) and 22:00Z (winter) into the trading-session W1 week and MN1 month", () => {
    const d1Stored: StoredCandle[] = [
      // Sunday 2024-06-30 21:00Z = Monday 2024-07-01 00:00 EEST (new week AND new month!)
      {
        id: 1,
        instrument: "XAUUSD",
        timeframe: "1d",
        timestamp: "2024-06-30T21:00:00.000Z",
        open: "2325.00",
        high: "2338.00",
        low: "2320.00",
        close: "2331.00",
        volume: "1000",
        source: "mt5",
        is_complete: true,
      },
      // Monday 2024-07-01 21:00Z = Tuesday 2024-07-02 00:00 EEST (same week & month)
      {
        id: 2,
        instrument: "XAUUSD",
        timeframe: "1d",
        timestamp: "2024-07-01T21:00:00.000Z",
        open: "2331.00",
        high: "2340.00",
        low: "2322.00",
        close: "2335.00",
        volume: "1200",
        source: "mt5",
        is_complete: true,
      },
      // Sunday 2024-12-01 22:00Z = Monday 2024-12-02 00:00 EET (winter Monday open)
      {
        id: 3,
        instrument: "XAUUSD",
        timeframe: "1d",
        timestamp: "2024-12-01T22:00:00.000Z",
        open: "2650.00",
        high: "2660.00",
        low: "2640.00",
        close: "2655.00",
        volume: "900",
        source: "mt5",
        is_complete: true,
      },
    ];
    const norm = normalizeCandles(d1Stored);
    const w1 = TIMEFRAME_SPECS.find((t) => t.id === "1w")!;
    const mn1 = TIMEFRAME_SPECS.find((t) => t.id === "1M")!;

    const weekly = aggregateCandles(norm, w1);
    expect(weekly.length).toBe(2);
    expect(weekly[0].timestamp).toBe("2024-07-01T00:00:00.000Z");
    expect(weekly[0].volume).toBe(2200);
    expect(weekly[1].timestamp).toBe("2024-12-02T00:00:00.000Z");

    const monthly = aggregateCandles(norm, mn1);
    expect(monthly.length).toBe(2);
    expect(monthly[0].timestamp).toBe("2024-07-01T00:00:00.000Z");
    expect(monthly[0].volume).toBe(2200);
    expect(monthly[1].timestamp).toBe("2024-12-01T00:00:00.000Z");
  });

  it("computes technical MarketAnalysisReport with bias, trend, MACD, RSI, and S/R pivots", () => {
    const candles = normalizeCandles(makeCandles(60));
    const report = analyzeMarket(candles);
    expect(report).not.toBeNull();
    expect(report!.bias).toBe("Bullish");
    expect(report!.score).toBeGreaterThan(0);
    expect(report!.trendRegime).toBe("Uptrend");
    expect(report!.resistance1).toBeGreaterThan(report!.support1);
    expect(report!.signals.length).toBeGreaterThan(0);
    expect(report!.summary).toContain("XAUUSD");
    expect(analyzeMarket(candles.slice(0, 3))).toBeNull();
  });
});
