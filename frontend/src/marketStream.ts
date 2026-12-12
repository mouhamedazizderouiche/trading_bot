/**
 * Authenticated Server-Sent Events (SSE) client for real-time MT5 market data.
 *
 * Uses fetch() + ReadableStream instead of native EventSource so the JWT stays
 * strictly in the Authorization header (never exposed in query strings or logs).
 */

export type StreamConnectionState = "disconnected" | "connecting" | "streaming" | "reconnecting";

type StreamHandlers = {
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
  instrument?: string;
  source?: string;
  onQuote: (payload: unknown) => void;
  onCandle: (payload: unknown) => void;
  onStateChange?: (state: StreamConnectionState) => void;
};

export function startMarketDataStream({
  authenticatedFetch,
  instrument = "XAUUSD",
  source = "mt5",
  onQuote,
  onCandle,
  onStateChange,
}: StreamHandlers): () => void {
  let stopped = false;
  let controller: AbortController | null = null;
  let reconnectTimer: number | null = null;
  let backoffMs = 1000;

  const setState = (state: StreamConnectionState) => {
    if (!stopped) onStateChange?.(state);
  };

  const scheduleReconnect = () => {
    if (stopped) return;
    setState("reconnecting");
    const delay = backoffMs;
    backoffMs = Math.min(backoffMs * 2, 10_000);
    reconnectTimer = window.setTimeout(() => {
      if (!stopped) void connect();
    }, delay);
  };

  const dispatchFrame = (rawFrame: string) => {
    let eventName = "message";
    const dataLines: string[] = [];

    for (const rawLine of rawFrame.split(/\r?\n/)) {
      if (!rawLine || rawLine.startsWith(":")) continue;
      if (rawLine.startsWith("event:")) {
        eventName = rawLine.slice(6).trim();
      } else if (rawLine.startsWith("data:")) {
        dataLines.push(rawLine.slice(5).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    try {
      const parsed: unknown = JSON.parse(dataLines.join("\n"));
      if (eventName === "quote") {
        onQuote(parsed);
      } else if (eventName === "candle") {
        onCandle(parsed);
      }
    } catch {
      // Ignore malformed SSE JSON frames
    }
  };

  const connect = async () => {
    if (stopped) return;
    if (typeof document !== "undefined" && document.visibilityState === "hidden") {
      scheduleReconnect();
      return;
    }

    controller = new AbortController();
    setState("connecting");

    try {
      const params = new URLSearchParams({ instrument, source });
      const response = await authenticatedFetch(
        `/api/v1/market-data/stream?${params.toString()}`,
        {
          headers: { Accept: "text/event-stream" },
          signal: controller.signal,
        },
      );

      if (stopped) return;
      if (!response.ok || !response.body) {
        if (response.status === 401) {
          setState("disconnected");
          return;
        }
        scheduleReconnect();
        return;
      }

      backoffMs = 1000;
      setState("streaming");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (!stopped) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          dispatchFrame(frame);
          boundary = buffer.indexOf("\n\n");
        }
      }

      if (!stopped) {
        scheduleReconnect();
      }
    } catch (err) {
      if (stopped) return;
      if (err instanceof DOMException && err.name === "AbortError") return;
      scheduleReconnect();
    } finally {
      controller = null;
    }
  };

  const handleVisibility = () => {
    if (stopped) return;
    if (document.visibilityState === "visible" && !controller) {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      backoffMs = 1000;
      void connect();
    }
  };

  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", handleVisibility);
  }

  // Brief startup delay avoids interfering with immediate post-login fetch bursts/tests.
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = null;
    if (!stopped) void connect();
  }, 250);

  return () => {
    stopped = true;
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    controller?.abort();
    controller = null;
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", handleVisibility);
    }
    setState("disconnected");
  };
}
