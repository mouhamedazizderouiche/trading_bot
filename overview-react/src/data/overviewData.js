// All values are illustrative placeholders. Replace with data from your FastAPI endpoints.

// Brand name is a pending product decision ("Aurelia Quant" vs "Trading Bot"); change it here only.
export const BRAND = { name: 'Aurelia Quant', initials: 'AQ' };

export const SCOPE_STATUS = { label: 'Demo · Read-only', time: '00:00 UTC' };

export const PAGE_INFO = {
  title: 'Overview',
  pair: 'XAUUSD · M5',
  subtitle: 'Institutional XAUUSD market research and strategy evaluation terminal',
};

export const STATUS_BANNER = {
  title: 'Read-Only Research Terminal · Demo / Simulation',
  subtitle: 'Illustrative sample market feed · No order execution or live capital',
  // Placeholder only: the UI must not claim a broker connection it has not observed.
  chips: [
    { id: 'mt5', dotClass: 'bg-status-positive', text: 'MT5 demo · connected (sample)', textClass: 'text-text-primary' },
    { id: 'overlay', icon: 'timeline', iconClass: 'text-gold-accent', text: 'SMA(20) Overlay', textClass: 'text-gold-accent' },
    { id: 'updated', icon: 'schedule', iconClass: 'text-text-secondary', text: 'Last update 00:00 UTC', textClass: 'text-text-secondary' },
  ],
};

export const NAV_ITEMS = [
  { id: 'overview', label: 'Overview', icon: 'dashboard' },
  { id: 'market-data', label: 'Market Data', icon: 'candlestick_chart' },
  { id: 'strategies', label: 'Strategies', icon: 'account_tree' },
  { id: 'signal-history', label: 'Signal History', icon: 'receipt_long' },
  { id: 'backtesting', label: 'Backtesting', icon: 'history' },
  { id: 'data-sources', label: 'Data Sources', icon: 'database' },
  { id: 'settings', label: 'Settings', icon: 'settings' },
];

export const HEADER_METRICS = [
  { label: 'Latest Price', value: '0000.00', icon: 'show_chart', iconClass: 'text-text-secondary', valueClass: 'text-text-primary' },
  { label: 'Daily Change', value: '+0.00%', icon: 'trending_up', iconClass: 'text-status-positive', valueClass: 'text-status-positive' },
  { label: 'Spread', value: '0.00 pts', icon: 'swap_horiz', iconClass: 'text-gold-accent', valueClass: 'text-gold-accent' },
];

export const TIMEFRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
export const DEFAULT_TIMEFRAME = 'M5';

export const CHART_OHLC = 'O: 0000.00 · H: 0000.00 · L: 0000.00 · C: 0000.00';
export const CURRENT_PRICE_TAG = { y: 43, label: '0000.00' };

// [wickTop, wickBottom, bodyTop, bodyHeight, direction, volumeHeight]
export const CANDLES = [
  [184, 226, 194, 20, 'up', 28], [168, 208, 176, 18, 'up', 36], [172, 204, 178, 14, 'down', 22],
  [154, 196, 164, 24, 'up', 40], [160, 192, 166, 16, 'down', 32], [174, 206, 182, 14, 'down', 26],
  [158, 200, 168, 22, 'up', 38], [136, 178, 144, 24, 'up', 46], [128, 160, 134, 14, 'up', 30],
  [132, 166, 138, 16, 'down', 24], [148, 184, 154, 18, 'down', 34], [164, 204, 172, 22, 'down', 44],
  [172, 206, 182, 14, 'up', 28], [150, 192, 160, 20, 'up', 36], [122, 170, 130, 28, 'up', 48],
  [124, 158, 132, 14, 'down', 32], [120, 154, 130, 16, 'up', 26], [100, 140, 110, 20, 'up', 38],
  [78, 124, 88, 22, 'up', 50], [84, 120, 90, 16, 'down', 32], [100, 138, 108, 18, 'down', 24],
  [118, 158, 126, 20, 'down', 36], [126, 160, 134, 14, 'up', 42], [114, 148, 120, 14, 'up', 30],
  [116, 152, 124, 16, 'down', 38], [134, 172, 142, 18, 'down', 26], [124, 166, 134, 22, 'up', 44],
  [94, 142, 104, 28, 'up', 52], [82, 118, 90, 14, 'up', 34], [86, 124, 92, 18, 'down', 28],
  [92, 128, 100, 14, 'up', 40], [96, 134, 102, 18, 'down', 32], [114, 152, 120, 18, 'down', 42],
  [120, 154, 128, 12, 'up', 26], [102, 140, 110, 18, 'up', 36], [72, 118, 80, 26, 'up', 48],
  [74, 108, 82, 14, 'down', 30], [64, 104, 72, 22, 'up', 38], [46, 88, 54, 18, 'up', 44],
  [38, 74, 46, 14, 'up', 34],
];

export const SMA_POINTS =
  '15,204 55,192 95,182 135,176 175,160 215,162 255,174 295,158 335,140 375,120 415,118 455,130 495,134 535,138 575,118 615,110 655,118 695,114 735,98 775,80 795,70';

export const PRICE_AXIS = [28, 88, 148, 208, 268].map((y) => ({ y, label: '0000.00' }));
export const TIME_AXIS = [160, 360, 560, 760].map((x) => ({ x, label: '00:00 UTC' }));

export const PARAM_CARDS = [
  { label: 'Data Coverage', type: 'text', value: '100.0%', valueClass: 'text-status-positive', barWidth: 'w-full', barColor: 'bg-status-positive', caption: '00,000 / 00,000 M5 bars' },
  { label: 'Session', type: 'chip', value: 'London / NY', barWidth: 'w-3/4', barColor: 'bg-gold-accent', caption: 'Primary overlap window' },
  { label: 'Volatility', type: 'chip', value: 'Moderate', barWidth: 'w-1/2', barColor: 'bg-text-secondary', caption: 'ATR(14): 00.00 pts (sample)' },
];

// `id` must be stable per signal (use the backend signal id once wired).
export const SIGNALS = [
  { id: 'sig-4', dir: 'up', text: '↑ Bullish · SMA Crossover (sample)', meta: 'XAUUSD · M5 · Logged', time: '00:00 UTC' },
  { id: 'sig-3', dir: 'down', text: '↓ Bearish · Mean Reversion Band (sample)', meta: 'XAUUSD · M15 · Logged', time: '00:00 UTC' },
  { id: 'sig-2', dir: 'up', text: '↑ Bullish · SMA Crossover (sample)', meta: 'XAUUSD · M5 · Evaluated', time: '00:00 UTC' },
  { id: 'sig-1', dir: 'down', text: '↓ Bearish · Session Breakout (sample)', meta: 'XAUUSD · H1 · Filtered', time: '00:00 UTC' },
];

export const INTEGRITY_ROWS = [
  { icon: 'check_circle', iconClass: 'text-status-positive', label: 'Data source health', value: 'MT5 Demo (Nominal)', valueClass: 'text-status-positive' },
  { icon: 'check_circle', iconClass: 'text-status-positive', label: 'Candle completeness', value: '100.0% (00,000)', valueClass: 'text-status-positive tabular-nums' },
  { icon: 'check_circle', iconClass: 'text-status-positive', label: 'Missing data status', value: '0 gaps detected', valueClass: 'text-text-secondary' },
  { icon: 'schedule', iconClass: 'text-text-secondary', label: 'Last successful update', value: '00:00 UTC', valueClass: 'text-text-secondary tabular-nums' },
];

export const SNAPSHOT_ROWS = [
  { icon: 'public', label: 'Market Session', value: 'London / NY', valueClass: 'text-text-primary' },
  { icon: 'bolt', label: 'Volatility (ATR 14)', value: '00.00 pts', valueClass: 'text-text-primary tabular-nums' },
  { icon: 'show_chart', label: 'Trend Regime', value: 'Range-bound', valueClass: 'text-text-primary' },
  { icon: 'schedule', label: 'Data Freshness', value: '00:00 UTC', valueClass: 'text-status-positive tabular-nums' },
  { icon: 'swap_horiz', label: 'Spread (Bid/Ask)', value: '0.00 pts', valueClass: 'text-text-primary tabular-nums' },
  // value is overridden at runtime by the timeframe selected in the chart panel
  { id: 'timeframe', icon: 'layers', label: 'Active Timeframe', value: 'M5', valueClass: 'text-gold-accent' },
];

export const STRATEGIES = [
  { name: 'SMA Crossover (sample)', meta: 'XAUUSD · M5 · 00:00 UTC', status: 'Active', dotClass: 'bg-status-positive', statusClass: 'text-status-positive' },
  { name: 'Mean Reversion Band (sample)', meta: 'XAUUSD · M15 · 00:00 UTC', status: 'Active', dotClass: 'bg-status-positive', statusClass: 'text-status-positive' },
  { name: 'Session Breakout (sample)', meta: 'XAUUSD · H1 · 00:00 UTC', status: 'Paused', dotClass: 'bg-status-warning', statusClass: 'text-status-warning' },
  { name: 'Volatility Filter (sample)', meta: 'XAUUSD · M5 · —', status: 'Standby', dotClass: 'bg-text-secondary', statusClass: 'text-text-secondary' },
];
