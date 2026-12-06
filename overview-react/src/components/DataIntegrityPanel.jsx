import { memo } from 'react';
import { Icon, PanelHeader } from './ui';
import { INTEGRITY_ROWS } from '../data/overviewData';

function DataIntegrityPanel({ rows = INTEGRITY_ROWS, onRefresh }) {
  return (
    <article className="bg-surface-panel border border-border-subtle rounded p-lg flex flex-col justify-between">
      <PanelHeader title="Data Integrity" className="mb-sm">
        <button type="button" aria-label="Refresh feed status" onClick={onRefresh} className="text-text-secondary hover:text-text-primary">
          <Icon name="refresh" className="text-[18px]" />
        </button>
      </PanelHeader>

      <div className="flex-1 flex flex-col justify-between divide-y divide-border-subtle">
        {rows.map((r, i) => (
          <div key={r.label} className={`${i === rows.length - 1 ? 'pt-sm' : 'py-sm'} flex items-center justify-between gap-sm`}>
            <div className="flex items-center gap-sm">
              <Icon name={r.icon} className={`text-[18px] ${r.iconClass}`} />
              <span className="text-body-md text-text-primary">{r.label}</span>
            </div>
            <span className={`font-mono text-mono-sm whitespace-nowrap ${r.valueClass}`}>{r.value}</span>
          </div>
        ))}
      </div>
    </article>
  );
}

export default memo(DataIntegrityPanel);
