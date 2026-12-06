import { memo } from 'react';
import { CANDLES, SMA_POINTS, PRICE_AXIS, TIME_AXIS, CURRENT_PRICE_TAG, DEFAULT_TIMEFRAME } from '../data/overviewData';

// Palette (mirrors tailwind.config.js tokens; SVG presentation attributes need raw values).
const UP = '#45B8A5'; // status-positive
const DOWN = '#D96B6B'; // status-negative
const GOLD = '#D6B15E'; // gold-accent
const GOLD_TINT = '#24221D'; // gold-tint
const GRID = '#263443'; // border-subtle
const AXIS_TEXT = '#8C9AA8'; // text-secondary
const colorOf = (dir) => (dir === 'up' ? UP : DOWN);

// Geometry of the illustrative 880x340 viewBox.
const VIEW_W = 880;
const VIEW_H = 340;
const PLOT_RIGHT = 810; // right edge of the plot; price axis sits to its right
const BASELINE_Y = 312; // volume/price baseline; time axis sits below
const CANDLE_STEP = 20;
const CANDLE_W = 10;
const H_GRID = PRICE_AXIS.map(({ y }) => y - 4); // grid line sits 4px above each label baseline
const V_GRID = [160, 360, 560];

// Illustrative SVG chart. Swap `candles` for real data once mapped to the same y-scale.
function CandlestickChart({ candles = CANDLES, smaPoints = SMA_POINTS, timeframe = DEFAULT_TIMEFRAME, showSma = true, priceTag = CURRENT_PRICE_TAG }) {
  return (
    // h-auto keeps the viewBox aspect ratio, so the chart fills its column at every width (no letterboxing).
    <svg viewBox={`0 0 ${VIEW_W} ${VIEW_H}`} className="w-full h-auto overflow-visible" role="img" aria-label={`Illustrative XAUUSD ${timeframe} Candlestick Chart`}>
      {/* Grid */}
      <g stroke={GRID} strokeWidth="1" strokeDasharray="2 4" opacity="0.7">
        {H_GRID.map((y) => (
          <line key={`h${y}`} x1="0" y1={y} x2={PLOT_RIGHT} y2={y} />
        ))}
        <line x1="0" y1={BASELINE_Y} x2={PLOT_RIGHT} y2={BASELINE_Y} strokeDasharray="0" />
        {V_GRID.map((x) => (
          <line key={`v${x}`} x1={x} y1="0" x2={x} y2={BASELINE_Y} />
        ))}
        <line x1={PLOT_RIGHT} y1="0" x2={PLOT_RIGHT} y2={BASELINE_Y} strokeDasharray="0" />
      </g>

      {/* Volume bars. Candles are a fixed positional window, so the slot index is a stable key. */}
      <g opacity="0.35">
        {candles.map(([, , , , dir, vol], i) => (
          // eslint-disable-next-line react/no-array-index-key
          <rect key={`v${i}`} x={CANDLE_W + i * CANDLE_STEP} y={BASELINE_Y - vol} width={CANDLE_W} height={vol} fill={colorOf(dir)} />
        ))}
      </g>

      {/* Candlesticks */}
      <g>
        {candles.map(([wTop, wBot, bTop, bH, dir], i) => (
          // eslint-disable-next-line react/no-array-index-key
          <g key={`c${i}`}>
            <line x1={15 + i * CANDLE_STEP} y1={wTop} x2={15 + i * CANDLE_STEP} y2={wBot} stroke={colorOf(dir)} strokeWidth="1.5" />
            <rect x={CANDLE_W + i * CANDLE_STEP} y={bTop} width={CANDLE_W} height={bH} fill={colorOf(dir)} />
          </g>
        ))}
      </g>

      {/* SMA(20) */}
      {showSma && <polyline fill="none" stroke={GOLD} strokeWidth="1.75" strokeDasharray="6 4" points={smaPoints} />}

      {/* Price axis */}
      <g fill={AXIS_TEXT} fontFamily="IBM Plex Mono, monospace" fontSize="11">
        {PRICE_AXIS.map(({ y, label }) => (
          <text key={y} x={PLOT_RIGHT + 8} y={y}>{label}</text>
        ))}
        <rect x={PLOT_RIGHT + 4} y={priceTag.y} width="62" height="20" rx="4" fill={GOLD_TINT} stroke={GOLD} strokeWidth="1" />
        <text x={PLOT_RIGHT + 10} y={priceTag.y + 14} fill={GOLD} fontWeight="500">{priceTag.label}</text>
      </g>

      {/* Time axis */}
      <g fill={AXIS_TEXT} fontFamily="IBM Plex Mono, monospace" fontSize="11" textAnchor="middle">
        {TIME_AXIS.map(({ x, label }) => (
          <text key={x} x={x} y="332">{label}</text>
        ))}
      </g>
    </svg>
  );
}

export default memo(CandlestickChart);
