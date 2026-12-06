import { memo } from 'react';
import { Icon, SampleBadge } from './ui';
import { HEADER_METRICS, PAGE_INFO, BRAND } from '../data/overviewData';

function Header({
  title = PAGE_INFO.title,
  pair = PAGE_INFO.pair,
  subtitle = PAGE_INFO.subtitle,
  metrics = HEADER_METRICS,
  initials = BRAND.initials,
  onOpenAccountMenu,
}) {
  return (
    <header className="flex items-center justify-between shrink-0">
      <div className="flex flex-col gap-xs">
        <div className="flex items-center gap-sm">
          <h1 className="font-title text-page-title text-text-primary">{title}</h1>
          <span className="inline-flex items-center gap-xs px-sm py-0.5 rounded-sm bg-gold-tint border border-gold-accent text-gold-accent font-mono text-mono-xs">
            {pair}
          </span>
          <SampleBadge className="px-sm" />
        </div>
        <p className="text-body-md text-text-secondary">{subtitle}</p>
      </div>

      <div className="flex items-center gap-md">
        {metrics.map((m) => (
          <div key={m.label} className="flex items-center gap-sm px-md py-sm rounded bg-surface-panel border border-border-subtle">
            <Icon name={m.icon} className={`text-[18px] ${m.iconClass}`} />
            <div className="flex flex-col">
              <span className="font-label text-label-sm uppercase text-text-secondary leading-tight">{m.label}</span>
              <span className={`font-mono text-mono-md tabular-nums leading-tight ${m.valueClass}`}>{m.value}</span>
            </div>
          </div>
        ))}

        <button
          type="button"
          aria-label="Account menu"
          onClick={onOpenAccountMenu}
          className="flex items-center gap-sm px-sm py-sm rounded bg-surface-panel border border-border-subtle hover:border-gold-accent transition-colors duration-state-change"
        >
          <span className="w-7 h-7 rounded-full bg-gold-tint border border-gold-accent flex items-center justify-center">
            <span className="font-mono text-mono-xs text-gold-accent">{initials}</span>
          </span>
          <Icon name="expand_more" className="text-[18px] text-text-secondary" />
        </button>
      </div>
    </header>
  );
}

export default memo(Header);
