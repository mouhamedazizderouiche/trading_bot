import { memo } from 'react';
import { Icon, PanelHeader } from './ui';
import { SIGNALS } from '../data/overviewData';

function SignalsPanel({ signals = SIGNALS, onFilter }) {
  return (
    <article className="bg-surface-panel border border-border-subtle rounded p-lg flex flex-col justify-between">
      <PanelHeader title="Recent Signals" className="mb-sm">
        <button type="button" aria-label="Filter signals" onClick={onFilter} className="text-text-secondary hover:text-text-primary">
          <Icon name="filter_list" className="text-[18px]" />
        </button>
      </PanelHeader>

      <div className="flex-1 flex flex-col justify-between divide-y divide-border-subtle">
        {signals.map((s, i) => (
          <div key={s.id} className={`${i === signals.length - 1 ? 'pt-sm' : 'py-sm'} flex items-center justify-between gap-sm`}>
            <div className="flex flex-col">
              <span data-qa="item-title" className={`font-mono text-mono-sm ${s.dir === 'up' ? 'text-status-positive' : 'text-status-negative'}`}>{s.text}</span>
              <span className="font-mono text-mono-xs text-text-secondary">{s.meta}</span>
            </div>
            <span className="font-mono text-mono-xs tabular-nums text-text-secondary whitespace-nowrap">{s.time}</span>
          </div>
        ))}
      </div>
    </article>
  );
}

export default memo(SignalsPanel);
