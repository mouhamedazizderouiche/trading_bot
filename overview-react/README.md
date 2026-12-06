# Overview page – React conversion

## Setup (Vite + React + Tailwind v3)
1. `npm i -D tailwindcss@3 postcss autoprefixer` (skip if already installed)
2. Replace/merge `tailwind.config.js` (custom colors, spacing, font sizes).
3. Add the 4 `<link>` tags from `index.html` into your app's `index.html` (IBM Plex + Material Symbols).
4. Import `src/index.css` in `main.jsx` (`import './index.css'`).
5. Use the page: `import Overview from './pages/Overview'` then `<Overview />`.

## Structure
- `src/pages/Overview.jsx` – page layout
- `src/components/*` – Sidebar, Header, StatusBanner, ChartPanel, CandlestickChart, SignalsPanel, DataIntegrityPanel, MarketSnapshot, StrategyMonitor, ui (Icon, SampleBadge, PanelHeader)
- `src/data/overviewData.js` – all placeholder data (replace with FastAPI responses)
