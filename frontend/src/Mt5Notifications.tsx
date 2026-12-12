import { useEffect, useState } from "react";
import {
  subscribeMt5Notifications,
  type Mt5Notification,
  type Mt5NotificationKind,
} from "./soundEffects";

const AUTO_DISMISS_MS = 4500;
const MAX_VISIBLE_TOASTS = 4;

const KIND_META: Record<
  Mt5NotificationKind,
  { icon: string; badge: string; toneClass: string }
> = {
  connect: { icon: "sensors", badge: "MT5 TERMINAL", toneClass: "is-connect" },
  disconnect: { icon: "wifi_off", badge: "MT5 CONNECTION", toneClass: "is-disconnect" },
  ok: { icon: "check_circle", badge: "MT5 JOURNAL", toneClass: "is-ok" },
  alert: { icon: "notifications_active", badge: "MT5 ALERT", toneClass: "is-alert" },
  candle: { icon: "candlestick_chart", badge: "MT5 MARKET", toneClass: "is-candle" },
  stop: { icon: "gpp_maybe", badge: "MT5 GUARD", toneClass: "is-stop" },
};

export default function Mt5Notifications() {
  const [items, setItems] = useState<Mt5Notification[]>([]);

  useEffect(() => {
    const timers = new Map<string, number>();

    const unsubscribe = subscribeMt5Notifications((note) => {
      setItems((prev) => [note, ...prev].slice(0, MAX_VISIBLE_TOASTS));
      const t = window.setTimeout(() => {
        setItems((prev) => prev.filter((item) => item.id !== note.id));
        timers.delete(note.id);
      }, AUTO_DISMISS_MS);
      timers.set(note.id, t);
    });

    return () => {
      unsubscribe();
      for (const t of timers.values()) {
        window.clearTimeout(t);
      }
      timers.clear();
    };
  }, []);

  if (items.length === 0) return null;

  return (
    <div
      className="mt5-toast-stack"
      role="region"
      aria-label="MT5 Notifications"
      aria-live="polite"
    >
      {items.map((item) => {
        const meta = KIND_META[item.kind];
        return (
          <div key={item.id} className={`mt5-toast ${meta.toneClass}`}>
            <div className="mt5-toast-icon" aria-hidden="true">
              <span className="material-symbols-outlined ov-icon-18">{meta.icon}</span>
            </div>
            <div className="mt5-toast-body">
              <div className="mt5-toast-top">
                <span className="mt5-toast-badge">{meta.badge}</span>
                <span className="mt5-toast-time">{item.timestampUtc}</span>
              </div>
              <div className="mt5-toast-title">{item.title}</div>
              <div className="mt5-toast-msg">{item.message}</div>
            </div>
            <button
              type="button"
              className="mt5-toast-close"
              aria-label="Dismiss notification"
              onClick={() =>
                setItems((prev) => prev.filter((entry) => entry.id !== item.id))
              }
            >
              ×
            </button>
          </div>
        );
      })}
    </div>
  );
}
