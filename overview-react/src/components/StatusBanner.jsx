import { memo } from 'react';
import { Icon } from './ui';
import { STATUS_BANNER } from '../data/overviewData';

function StatusBanner({ title = STATUS_BANNER.title, subtitle = STATUS_BANNER.subtitle, chips = STATUS_BANNER.chips }) {
  return (
    <section data-qa="status-banner" aria-label="Scope and status" className="px-lg py-md rounded bg-gold-tint border border-gold-accent flex flex-wrap items-center justify-between gap-md shrink-0">
      <div className="flex items-center gap-md">
        <div className="w-10 h-10 rounded bg-surface-panel border border-gold-accent flex items-center justify-center shrink-0">
          <Icon name="verified_user" className="text-[20px] text-gold-accent" />
        </div>
        <div className="flex flex-col">
          <span className="font-title text-panel-title text-gold-accent leading-tight">{title}</span>
          <span className="text-body-md text-text-secondary leading-tight">{subtitle}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-sm">
        {chips.map((c) => (
          <div key={c.id} className="inline-flex items-center gap-xs px-md py-xs rounded bg-surface-panel border border-border-subtle whitespace-nowrap">
            {c.dotClass ? <span className={`w-2 h-2 rounded-full ${c.dotClass}`} /> : <Icon name={c.icon} className={`text-[16px] ${c.iconClass}`} />}
            <span className={`font-mono text-mono-xs ${c.textClass}`}>{c.text}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

export default memo(StatusBanner);
