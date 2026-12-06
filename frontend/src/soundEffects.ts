/**
 * Lightweight Web Audio API sound effects for the Aurelia Market Terminal.
 * Zero external audio assets; fails silently in headless/test environments.
 */

const SOUND_PREF_KEY = "xau-terminal-sfx-enabled-v1";

let sharedCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  try {
    if (!sharedCtx) {
      sharedCtx = new Ctor();
    }
    if (sharedCtx.state === "suspended") {
      void sharedCtx.resume();
    }
    return sharedCtx;
  } catch {
    return null;
  }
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

function playTone(
  frequency: number,
  durationSec: number,
  volume: number,
  type: OscillatorType = "sine",
  delaySec = 0,
): void {
  const ctx = getAudioContext();
  if (!ctx) return;

  try {
    const start = ctx.currentTime + delaySec;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(frequency, start);

    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(volume, start + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + durationSec);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(start);
    osc.stop(start + durationSec + 0.01);
  } catch {
    // Ignore autoplay / audio device errors
  }
}

/** Subtle crisp tactile click for timeframe / filter switching. */
export function playUiClick(enabled: boolean): void {
  if (!enabled) return;
  playTone(620, 0.045, 0.035, "triangle");
}

/** Institutional two-note gold chime when Market Analysis completes. */
export function playAnalysisChime(enabled: boolean): void {
  if (!enabled) return;
  playTone(587.33, 0.14, 0.05, "sine", 0);      // D5
  playTone(880.0, 0.22, 0.055, "sine", 0.09);   // A5
}

/** Subtle upward/downward live tick ping when a fresh MT5 quote arrives. */
export function playPriceTick(enabled: boolean, direction: "up" | "down"): void {
  if (!enabled) return;
  playTone(direction === "up" ? 740 : 440, 0.06, 0.025, "sine");
}

/** Crisp confirmation ping when plotting Support/Resistance or horizontal levels. */
export function playLevelPlotPing(enabled: boolean): void {
  if (!enabled) return;
  playTone(523.25, 0.08, 0.04, "triangle", 0);
  playTone(659.25, 0.11, 0.04, "triangle", 0.06);
}
