import { memo } from 'react';
import { Icon, PanelHeader } from './ui';
import { SNAPSHOT_ROWS } from '../data/overviewData';

function MarketSnapshot({ rows = SNAPSHOT_ROWS, activeTimeframe }) {
  return (
    <article className="bg-surface-panel border border-border-subtle rounded p-lg flex flex-col justify-between gap-md">
      <PanelHeader title="Market Snapshot">
        <Icon name="analytics" className="text-[20px] text-gold-accent" />
      </PanelHeader>

      <div className="flex flex-col divide-y divide-border-subtle">
        {rows.map((r) => {
          const isTf = r.id === 'timeframe';
          return (
            <div key={r.label} className="py-sm flex items-center justify-between">
              <div className="flex items-center gap-sm">
                <Icon name={r.icon} className="text-[18px] text-text-secondary" />
                <span className="text-body-md text-text-secondary">{r.label}</span>
              </div>
              <span data-qa={isTf ? 'snapshot-timeframe' : undefined} className={`font-mono text-mono-sm ${r.valueClass}`}>
                {isTf && activeTimeframe ? activeTimeframe : r.value}
              </span>
            </div>
          );
        })}
      </div>

      <div className="px-md py-sm rounded bg-gold-tint border border-gold-accent flex items-center justify-center gap-sm text-gold-accent">
        <Icon name="visibility" className="text-[16px]" />
        <span className="font-mono text-mono-xs uppercase">Sample Data · Read-Only Mode</span>
      </div>
    </article>
  );
}

export default memo(MarketSnapshot);
