import { memo } from 'react';
import { Icon } from './ui';
import { NAV_ITEMS, BRAND, SCOPE_STATUS } from '../data/overviewData';

function Sidebar({ active = 'overview', onNavigate, items = NAV_ITEMS, brand = BRAND.name, scope = SCOPE_STATUS }) {
  return (
    <aside className="w-[240px] shrink-0 min-h-screen bg-surface-sidebar border-r border-border-subtle flex flex-col justify-between">
      <div>
        <div className="h-[72px] px-md flex items-center gap-sm">
          <div className="w-9 h-9 rounded bg-gold-accent flex items-center justify-center shrink-0">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path d="M4 15L10 4L16 15H13.4L10 9L6.6 15H4Z" fill="#0B1017" />
              <rect x="8.5" y="12.5" width="3" height="2.5" fill="#0B1017" />
            </svg>
          </div>
          <span className="font-title text-panel-title text-text-primary">{brand}</span>
        </div>

        <nav aria-label="Primary Navigation" className="px-sm py-sm flex flex-col gap-xs">
          {items.map((item) => {
            const isActive = item.id === active;
            return (
              <a
                key={item.id}
                href={`#${item.id}`}
                aria-current={isActive ? 'page' : undefined}
                onClick={(e) => {
                  if (onNavigate) {
                    e.preventDefault();
                    onNavigate(item.id);
                  }
                }}
                className={`h-10 px-md rounded flex items-center gap-sm ${
                  isActive
                    ? 'bg-gold-accent text-on-gold-accent font-medium'
                    : 'text-text-secondary hover:text-text-primary hover:bg-surface-panel transition-colors duration-state-change'
                }`}
              >
                <Icon name={item.icon} className="text-[20px]" />
                <span className="text-body-medium">{item.label}</span>
              </a>
            );
          })}
        </nav>
      </div>

      <div className="p-md border-t border-border-subtle">
        <div role="status" className="flex items-center gap-sm p-sm rounded bg-surface-panel border border-border-subtle text-text-secondary">
          <span className="w-8 h-8 rounded-full bg-gold-tint border border-gold-accent flex items-center justify-center shrink-0">
            <Icon name="lock" className="text-[16px] text-gold-accent" />
          </span>
          <div className="flex flex-col">
            <span className="text-body-medium text-text-primary leading-tight">{scope.label}</span>
            <span className="font-mono text-mono-xs text-text-secondary leading-tight">{scope.time}</span>
          </div>
        </div>
      </div>
    </aside>
  );
}

export default memo(Sidebar);
