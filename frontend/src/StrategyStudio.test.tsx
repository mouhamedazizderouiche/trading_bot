import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import StrategyStudio from "./StrategyStudio";

afterEach(() => {
  cleanup();
});

function jsonRes(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_DISCOVERY = [
  {
    slug: "gold-volume-profile",
    name: "Gold Volume Profile",
    creator: "@xau_quant",
    instrument: "XAUUSD",
    timeframe: "H4",
    category: "Reversal",
    version: 1,
    description: "Rolling Volume Profile reversal for XAUUSD.",
    configuration: { type: "gold_volume_profile", lookback_bars: 42 },
    rules: {
      entries: ["BUY on VAL sweep & reclaim"],
      exits: ["Stop loss at 1.4x ATR"],
      risk_and_sizing: ["1% risk per trade"],
      filters: ["Completed candles only"],
    },
    benchmark_metrics: {
      initial_equity: 10000,
      final_equity: 11250,
      realized_pnl: 1250,
      net_return_pct: 12.5,
      win_rate_pct: 58.3,
      total_trades: 24,
      winning_trades: 14,
      losing_trades: 10,
      profit_factor: 1.65,
      max_drawdown_pct: 4.2,
      sharpe_ratio: 1.4,
      avg_r_multiple: 0.52,
      start_timestamp: "2026-09-01T00:00:00Z",
      end_timestamp: "2026-10-30T00:00:00Z",
    },
    benchmark_equity_curve: [
      { timestamp: "2026-09-01T00:00:00Z", equity: 10000, drawdown_pct: 0 },
      { timestamp: "2026-10-30T00:00:00Z", equity: 11250, drawdown_pct: 0 },
    ],
    data_mode: "benchmark_sample",
  },
];

describe("StrategyStudio", () => {
  it("renders Discovery cards and toggles between Results and Rules", async () => {
    const authFetch = vi.fn(async () => jsonRes(SAMPLE_DISCOVERY));

    render(
      <StrategyStudio
        mode="discovery"
        authenticatedFetch={authFetch}
        onSavedToVault={vi.fn(async () => {})}
        onSwitchToBuilder={vi.fn()}
        draftTemplate={null}
        onSelectTemplate={vi.fn()}
      />,
    );

    expect(await screen.findByText("Gold Volume Profile")).toBeTruthy();
    expect(screen.getByText("58.3%")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Rules" }));
    expect(screen.getByText("BUY on VAL sweep & reclaim")).toBeTruthy();
  });

  it("extracts rules from a prompt and runs deterministic backtest in Builder mode", async () => {
    const authFetch = vi.fn(async (url: string) => {
      if (url.includes("/studio/parse")) {
        return jsonRes({
          name: "Engulfing Trap (M5)",
          instrument: "XAUUSD",
          timeframe: "M5",
          category: "Reversal",
          description: "Liquidity sweep engulfing trap",
          configuration: {
            type: "engulfing_trap",
            swing_lookback: 12,
            volume_lookback: 10,
            volume_mult: 1.1,
            atr_period: 14,
            min_body_atr_ratio: 0.4,
            atr_stop_mult: 1.3,
            risk_reward: 2.0,
          },
          rules: {
            entries: ["BUY trap after swing-low sweep"],
            exits: ["Take profit at 2.0R"],
            risk_and_sizing: ["Fixed % risk"],
            filters: ["Volume confirmation"],
          },
          assumptions: ["Requires completed candles."],
        });
      }
      return jsonRes({
        instrument: "XAUUSD",
        timeframe: "M5",
        source: "xau_benchmark",
        data_mode: "benchmark_sample",
        candles_evaluated: 360,
        configuration: { type: "engulfing_trap" },
        rules: {
          entries: ["BUY trap after swing-low sweep"],
          exits: ["Take profit at 2.0R"],
          risk_and_sizing: ["Fixed % risk"],
          filters: ["Volume confirmation"],
        },
        metrics: SAMPLE_DISCOVERY[0].benchmark_metrics,
        equity_curve: SAMPLE_DISCOVERY[0].benchmark_equity_curve,
        signals: [],
        trades: [],
      });
    });

    render(
      <StrategyStudio
        mode="builder"
        authenticatedFetch={authFetch}
        onSavedToVault={vi.fn(async () => {})}
        onSwitchToBuilder={vi.fn()}
        draftTemplate={null}
        onSelectTemplate={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /extract structured rules/i }));
    expect(await screen.findByText("Engulfing Trap (M5)")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /run deterministic backtest/i }));
    await waitFor(() => {
      expect(screen.getByText("XAUUSD Benchmark Sample")).toBeTruthy();
    });
  });
});
