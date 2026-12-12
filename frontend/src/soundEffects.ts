/**
 * Pro trading-psychology Web Audio engine + MT5-style notification event bus.
 *
 * Audio design principles (low-fatigue, calm focus):
 * - Every tone passes through a warm low-pass filter (~2200 Hz) to eliminate
 *   harsh digital buzz (no raw square/sawtooth stress waves).
 * - Consonant intervals (perfect 5ths, major 9ths) reinforce composure rather than FOMO.
 * - Live tick audio is softly filtered and throttled (900 ms) to prevent tick fatigue.
 * - Unlocks automatically on the first user gesture; fails silently in headless/test runs.
 */

const SOUND_PREF_KEY = "xau-terminal-sfx-enabled-v1";
const VOLUME_PREF_KEY = "xau-terminal-sfx-volume-v2";

export type Mt5NotificationKind = "connect" | "disconnect" | "ok" | "alert" | "candle" | "stop";

export type Mt5Notification = {
  id: string;
  kind: Mt5NotificationKind;
  title: string;
  message: string;
  timestampUtc: string;
};

type NotificationListener = (note: Mt5Notification) => void;
const notificationListeners = new Set<NotificationListener>();

export function subscribeMt5Notifications(listener: NotificationListener): () => void {
  notificationListeners.add(listener);
  return () => {
    notificationListeners.delete(listener);
  };
}

export function emitMt5Notification(
  kind: Mt5NotificationKind,
  title: string,
  message: string,
): void {
  if (notificationListeners.size === 0) return;
  const now = new Date();
  const timestampUtc = `${now.toISOString().slice(11, 19)} UTC`;
  const note: Mt5Notification = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    kind,
    title,
    message,
    timestampUtc,
  };
  for (const listener of notificationListeners) {
    listener(note);
  }
}

let sharedCtx: AudioContext | null = null;
let sharedCompressor: DynamicsCompressorNode | null = null;
let unlockRegistered = false;
let lastTickSoundMs = 0;

function getAudioContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  try {
    if (!sharedCtx) {
      sharedCtx = new Ctor();
      sharedCompressor = sharedCtx.createDynamicsCompressor();
      sharedCompressor.threshold.setValueAtTime(-6, sharedCtx.currentTime);
      sharedCompressor.knee.setValueAtTime(12, sharedCtx.currentTime);
      sharedCompressor.ratio.setValueAtTime(6, sharedCtx.currentTime);
      sharedCompressor.attack.setValueAtTime(0.003, sharedCtx.currentTime);
      sharedCompressor.release.setValueAtTime(0.15, sharedCtx.currentTime);
      sharedCompressor.connect(sharedCtx.destination);
    }
    if (sharedCtx.state === "suspended") {
      void sharedCtx.resume();
    }
    return sharedCtx;
  } catch {
    return null;
  }
}

/** Register one-time user-gesture unlock so browsers allow Web Audio immediately. */
export function initAudioUnlock(): void {
  if (typeof window === "undefined" || unlockRegistered) return;
  unlockRegistered = true;

  const unlock = () => {
    const ctx = getAudioContext();
    if (ctx && ctx.state === "suspended") {
      void ctx.resume();
    }
    window.removeEventListener("pointerdown", unlock);
    window.removeEventListener("keydown", unlock);
  };

  window.addEventListener("pointerdown", unlock, { passive: true });
  window.addEventListener("keydown", unlock, { passive: true });
}

export function readSoundEnabled(): boolean {
  try {
    const raw = window.localStorage.getItem(SOUND_PREF_KEY);
    return raw === null ? true : raw === "true";
  } catch {
    return true;
  }
}

export function writeSoundEnabled(enabled: boolean): void {
  try {
    window.localStorage.setItem(SOUND_PREF_KEY, enabled ? "true" : "false");
  } catch {
    // Ignore storage errors
  }
}

export function readSoundVolume(): number {
  try {
    const raw = window.localStorage.getItem(VOLUME_PREF_KEY);
    const parsed = raw !== null ? Number(raw) : NaN;
    if (Number.isFinite(parsed) && parsed >= 0.1 && parsed <= 1.0) {
      return parsed;
    }
    return 1.0;
  } catch {
    return 1.0;
  }
}

export function writeSoundVolume(volume: number): void {
  try {
    const clamped = Math.max(0.1, Math.min(1.0, volume));
    window.localStorage.setItem(VOLUME_PREF_KEY, String(clamped));
  } catch {
    // Ignore storage errors
  }
}

/** Warm, loud, low-pass-filtered acoustic tone routed through a soft limiter. */
function playWarmTone(
  frequency: number,
  durationSec: number,
  baseVolume: number,
  type: OscillatorType = "sine",
  delaySec = 0,
  cutoffHz = 2600,
  endFrequency?: number,
): void {
  const ctx = getAudioContext();
  if (!ctx) return;

  const peak = Math.min(1.0, Math.max(0.05, baseVolume * readSoundVolume()));

  try {
    const start = ctx.currentTime + delaySec;
    const osc = ctx.createOscillator();
    const filter = ctx.createBiquadFilter();
    const gain = ctx.createGain();

    osc.type = type;
    osc.frequency.setValueAtTime(frequency, start);
    if (endFrequency !== undefined) {
      osc.frequency.exponentialRampToValueAtTime(endFrequency, start + durationSec);
    }

    filter.type = "lowpass";
    filter.frequency.setValueAtTime(cutoffHz, start);
    filter.Q.setValueAtTime(0.7, start);

    const attack = Math.min(0.015, durationSec * 0.2);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(peak, start + attack);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + durationSec);

    osc.connect(filter);
    filter.connect(gain);
    gain.connect(sharedCompressor ?? ctx.destination);

    osc.start(start);
    osc.stop(start + durationSec + 0.02);
  } catch {
    // Ignore autoplay / audio device errors
  }
}

/** Calm institutional MT5 connection chime (loud warm C5 -> G5 -> D6 major-9th lift). */
export function playMt5Connect(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(523.25, 0.24, 0.85, "triangle", 0, 2600);    // C5
  playWarmTone(783.99, 0.28, 0.9, "triangle", 0.09, 2800);  // G5
  playWarmTone(1174.66, 0.42, 0.8, "sine", 0.18, 3000);     // D6
  playWarmTone(523.25, 0.42, 0.55, "sine", 0.18, 2000);     // Warm C5 body
}

/** Composed MT5 disconnect cue (loud descending perfect 4th D5 -> A4, zero panic). */
export function playMt5Disconnect(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(587.33, 0.24, 0.85, "triangle", 0, 2000);    // D5
  playWarmTone(440.0, 0.38, 0.95, "triangle", 0.14, 1800);  // A4
}

/** Authentic loud MT5 trade/confirm chime (warm E5 -> A5 + rich fifth overtone). */
export function playMt5OrderOk(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(659.25, 0.18, 0.88, "triangle", 0, 2600);    // E5
  playWarmTone(880.0, 0.34, 0.98, "triangle", 0.08, 2800);  // A5
  playWarmTone(1318.51, 0.36, 0.6, "sine", 0.08, 3200);     // E6 shimmer
}

/** Focused, loud MT5 alert double-chime (warm A5 -> E6). */
export function playMt5Alert(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(880.0, 0.16, 0.95, "triangle", 0, 2800);     // A5
  playWarmTone(1318.51, 0.26, 0.92, "triangle", 0.12, 3200);// E6
}

/** Grounded, loud stop/risk warning (low-mid E4 -> D4 -> B3, calm focus). */
export function playMt5StopAlert(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(329.63, 0.18, 0.92, "triangle", 0, 1800);    // E4
  playWarmTone(293.66, 0.2, 0.94, "triangle", 0.14, 1700);  // D4
  playWarmTone(246.94, 0.38, 0.98, "triangle", 0.28, 1600); // B3
}

/** Clear wood-bell chime when a new MT5 completed candle closes. */
export function playMt5CandleClose(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(783.99, 0.16, 0.78, "triangle", 0, 2600);    // G5
  playWarmTone(1046.5, 0.28, 0.75, "sine", 0.07, 2800);     // C6
}

/** Crisp tactile wooden click for UI controls. */
export function playUiClick(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(680, 0.055, 0.62, "triangle", 0, 2200, 460);
}

/** Warm loud two-note chime when analysis or session actions complete. */
export function playAnalysisChime(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(587.33, 0.2, 0.85, "triangle", 0, 2500);     // D5
  playWarmTone(880.0, 0.32, 0.92, "sine", 0.1, 2800);       // A5
}

/** Clear, low-fatigue live MT5 tick pulse (900 ms cooldown, warm filtered triangle). */
export function playPriceTick(enabled: boolean, direction: "up" | "down"): void {
  if (!enabled) return;
  const now = Date.now();
  if (now - lastTickSoundMs < 900) return;
  lastTickSoundMs = now;

  if (direction === "up") {
    playWarmTone(700, 0.075, 0.65, "triangle", 0, 2400, 820);
  } else {
    playWarmTone(520, 0.075, 0.65, "triangle", 0, 2000, 440);
  }
}

/** Clear confirmation chime when plotting Support/Resistance levels. */
export function playLevelPlotPing(enabled: boolean): void {
  if (!enabled) return;
  playWarmTone(523.25, 0.14, 0.8, "triangle", 0, 2400);     // C5
  playWarmTone(783.99, 0.24, 0.88, "sine", 0.07, 2600);     // G5
}
