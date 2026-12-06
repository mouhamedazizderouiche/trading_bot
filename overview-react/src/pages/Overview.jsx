import { useState } from 'react';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import StatusBanner from '../components/StatusBanner';
import ChartPanel from '../components/ChartPanel';
import SignalsPanel from '../components/SignalsPanel';
import DataIntegrityPanel from '../components/DataIntegrityPanel';
import MarketSnapshot from '../components/MarketSnapshot';
import StrategyMonitor from '../components/StrategyMonitor';
import { DEFAULT_TIMEFRAME } from '../data/overviewData';

export default function Overview() {
  const [activeNav, setActiveNav] = useState('overview');
  const [timeframe, setTimeframe] = useState(DEFAULT_TIMEFRAME);

  return (
    <div className="w-full min-w-[1280px] min-h-screen bg-surface-canvas text-text-primary flex">
      <Sidebar active={activeNav} onNavigate={setActiveNav} />

      <div className="flex-1 flex flex-col min-w-0 p-lg gap-md">
        <Header />
        <StatusBanner />

        <main className="flex-1 grid grid-cols-[1fr_420px] gap-md min-h-0">
          <div className="flex flex-col gap-md min-w-0">
            <ChartPanel timeframe={timeframe} onTimeframeChange={setTimeframe} />
            {/* Side by side from 1600px; stacked below so panel text never wraps or clips. */}
            <div className="grid grid-cols-1 min-[1600px]:grid-cols-2 gap-md flex-1">
              <SignalsPanel />
              <DataIntegrityPanel />
            </div>
          </div>

          <div className="flex flex-col gap-md">
            <MarketSnapshot activeTimeframe={timeframe} />
            <StrategyMonitor />
          </div>
        </main>
      </div>
    </div>
  );
}
