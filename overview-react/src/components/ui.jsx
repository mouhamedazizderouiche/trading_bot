export function Icon({ name, className = '' }) {
  return (
    <span className={`material-symbols-outlined ${className}`} aria-hidden="true">
      {name}
    </span>
  );
}

// `className` replaces the default horizontal padding (px-xs) when given, so classes never conflict.
export function SampleBadge({ className = 'px-xs', label = 'SAMPLE DATA' }) {
  return (
    <span
      className={`font-mono text-mono-xs uppercase text-text-secondary bg-surface-elevated border border-border-subtle rounded-sm py-0.5 whitespace-nowrap ${className}`}
    >
      {label}
    </span>
  );
}

export function PanelHeader({ title, children, className = '' }) {
  return (
    <header className={`flex items-center justify-between ${className}`}>
      <div className="flex items-center gap-sm">
        <h2 className="font-title text-panel-title text-text-primary">{title}</h2>
        <SampleBadge />
      </div>
      {children}
    </header>
  );
}
