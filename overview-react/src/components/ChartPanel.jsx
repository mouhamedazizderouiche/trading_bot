import { memo, useRef, useState } from 'react';
import { Icon, SampleBadge } from './ui';
import CandlestickChart from './CandlestickChart';
import { TIMEFRAMES, DEFAULT_TIMEFRAME, PARAM_CARDS, CHART_OHLC } from '../data/overviewData';

const CHART_PANEL_ID = 'overview-chart-panel';
const tabId = (tf) => `overview-tf-${tf}`;

function ChartPanel({
  timeframe = DEFAULT_TIMEFRAME,
  onTimeframeChange,
  timeframes = TIMEFRAMES,
  paramCards = PARAM_CARDS,
  ohlc = CHART_OHLC,
  onOpenSettings,
}) {
  const [showSma, setShowSma] = useState(true);
  const tabRefs = useRef({});

  const select = (tf, focus = false) => {
    onTimeframeChange?.(tf);
    if (focus) tabRefs.current[tf]?.focus();
  };

  // WAI-ARIA tabs pattern: roving tabindex, arrows move + select (wrapping), Home/End jump.
  const onTabKeyDown = (e) => {
    const i = timeframes.indexOf(timeframe);
    const last = timeframes.length - 1;
    const next = { ArrowRight: i === last ? 0 : i + 1, ArrowLeft: i === 0 ? last : i - 1, Home: 0, End: last }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    select(timeframes[next], true);
  };

  return (
    <article className="bg-surface-panel border border-border-subtle rounded p-lg flex flex-col gap-md">
      <header className="flex flex-wrap items-center justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <div className="flex items-center gap-sm">
            <h2 className="font-title text-panel-title text-text-primary whitespace-nowrap">XAUUSD · {timeframe} Price Structure</h2>
            <SampleBadge />
          </div>
          <p className="font-mono text-mono-xs text-text-secondary">{ohlc}</p>
        </div>

        <div className="flex items-center gap-sm">
          <div role="tablist" aria-label="Chart Timeframe" className="inline-flex items-center bg-surface-canvas border border-border-subtle rounded p-xs gap-xs">
            {timeframes.map((tf) => {
              const selected = tf === timeframe;
              return (
                <button
                  key={tf}
                  ref={(el) => { tabRefs.current[tf] = el; }}
                  id={tabId(tf)}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={CHART_PANEL_ID}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => select(tf)}
                  onKeyDown={onTabKeyDown}
                  className={
                    selected
                      ? 'px-md py-xs rounded-sm bg-gold-accent text-on-gold-accent font-medium'
                      : 'px-sm py-xs rounded-sm text-text-secondary hover:text-text-primary'
                  }
                >
                  <span className="font-mono text-mono-xs">{tf}</span>
                </button>
              );
            })}
          </div>

          <button
            type="button"
            data-qa="sma-toggle"
            aria-pressed={showSma}
            aria-label="SMA (20) overlay"
            onClick={() => setShowSma((v) => !v)}
            className={`inline-flex items-center gap-xs bg-surface-elevated border hover:border-gold-accent rounded px-md py-sm transition-colors duration-state-change ${
              showSma ? 'border-border-subtle text-text-primary' : 'border-border-subtle text-text-secondary'
            }`}
          >
            <span className={`w-2.5 h-0.5 inline-block ${showSma ? 'bg-gold-accent' : 'bg-text-secondary'}`} />
            <span className="font-mono text-mono-xs">SMA</span>
          </button>

          <button
            type="button"
            aria-label="Chart display settings"
            onClick={onOpenSettings}
            className="p-sm rounded border border-border-subtle bg-surface-elevated text-text-secondary hover:text-text-primary transition-colors duration-state-change"
          >
            <Icon name="tune" className="text-[18px]" />
          </button>
        </div>
      </header>

      {/* Chart + 280px parameter column from 1600px; below that the cards move under the chart. */}
      <div data-qa="chart-grid" className="grid grid-cols-1 min-[1600px]:grid-cols-[1fr_280px] gap-lg items-stretch">
        <div
          id={CHART_PANEL_ID}
          role="tabpanel"
          aria-labelledby={tabId(timeframe)}
          className="flex flex-col justify-between bg-surface-canvas border border-border-subtle rounded p-md"
        >
          <div className="flex items-center justify-between mb-xs">
            <span className="font-mono text-mono-xs uppercase text-text-secondary bg-surface-panel border border-border-subtle rounded-sm px-sm py-0.5">
              ILLUSTRATIVE
            </span>
            <div className="flex items-center gap-md">
              {showSma && (
                <span className="inline-flex items-center gap-xs font-mono text-mono-xs text-gold-accent">
                  <span className="w-3 border-t-2 border-dashed border-gold-accent inline-block" />
                  SMA (20)
                </span>
              )}
              <span className="inline-flex items-center gap-xs font-mono text-mono-xs text-text-secondary">
                <span className="w-2 h-2 bg-status-positive inline-block rounded-sm" />
                Up
              </span>
              <span className="inline-flex items-center gap-xs font-mono text-mono-xs text-text-secondary">
                <span className="w-2 h-2 bg-status-negative inline-block rounded-sm" />
                Down
              </span>
            </div>
          </div>
          <CandlestickChart timeframe={timeframe} showSma={showSma} />
        </div>

        <div className="grid grid-cols-1 min-[1600px]:flex min-[1600px]:flex-col justify-between gap-md">
          {paramCards.map((card) => (
            <div key={card.label} className="flex-1 bg-surface-canvas border border-border-subtle rounded p-md flex flex-col justify-between gap-sm min-[1600px]:gap-0">
              <div className="flex items-center justify-between">
                <span className="text-body-medium text-text-secondary">{card.label}</span>
                {card.type === 'text' ? (
                  <span className={`font-mono text-mono-md tabular-nums ${card.valueClass}`}>{card.value}</span>
                ) : (
                  <span className="px-sm py-xs rounded bg-surface-panel border border-border-subtle font-mono text-mono-xs text-text-primary">
                    {card.value}
                  </span>
                )}
              </div>
              <div className="w-full h-2 rounded-full bg-surface-panel overflow-hidden">
                <div className={`${card.barWidth} h-full ${card.barColor} rounded-full`} />
              </div>
              <span className="font-mono text-mono-xs tabular-nums text-text-secondary">{card.caption}</span>
            </div>
          ))}
        </div>
      </div>
    </article>
  );
}

export default memo(ChartPanel);
