import { memo } from 'react';
import { Icon, PanelHeader } from './ui';
import { STRATEGIES } from '../data/overviewData';

function StrategyMonitor({ strategies = STRATEGIES, onOpenStrategies }) {
  return (
    <article className="flex-1 bg-surface-panel border border-border-subtle rounded p-lg flex flex-col gap-md">
      <PanelHeader title="Strategy Monitor">
        <button type="button" aria-label="Open Strategies" onClick={onOpenStrategies} className="text-text-secondary hover:text-text-primary">
          <Icon name="open_in_new" className="text-[18px]" />
        </button>
      </PanelHeader>

      <div className="flex-1 flex flex-col justify-between gap-sm">
        {strategies.map((s) => (
          <div key={s.name} className="p-sm rounded bg-surface-canvas border border-border-subtle flex items-center justify-between">
            <div className="flex items-center gap-sm">
              <span className={`w-2 h-2 rounded-full ${s.dotClass}`} />
              <div className="flex flex-col">
                <span data-qa="item-title" className="text-body-medium text-text-primary">{s.name}</span>
                <span className="font-mono text-mono-xs text-text-secondary">{s.meta}</span>
              </div>
            </div>
            <span className={`px-sm py-xs rounded-sm bg-surface-elevated border border-border-subtle font-mono text-mono-xs ${s.statusClass}`}>
              {s.status}
            </span>
          </div>
        ))}
      </div>
    </article>
  );
}

export default memo(StrategyMonitor);
