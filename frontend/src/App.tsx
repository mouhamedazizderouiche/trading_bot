import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import AiBotLiveStudio from "./AiBotLiveStudio";
import MarketChart from "./MarketChart";
import MarketDataTerminal from "./MarketDataTerminal";
import {
  startMarketDataStream,
  type StreamConnectionState,
} from "./marketStream";
import Mt5Notifications from "./Mt5Notifications";
import {
  emitMt5Notification,
  initAudioUnlock,
  playMt5CandleClose,
  playMt5Connect,
  playMt5Disconnect,
  readSoundEnabled,
} from "./soundEffects";
import PositionsLogsPage from "./PositionsLogsPage";
import StrategyWorkspace from "./StrategyWorkspace";
import TradingOverview2026 from "./TradingOverview2026";

type LoginResponse = {
  access_token: string;
  token_type: string;
  expires_in: number;
};

type Account = {
  id: number;
  name: string;
  currency: string;
  created_at: string;
};

type MarketQuote = {
  id: number;
  instrument: string;
  bid: string | number;
  ask: string | number;
  timestamp: string;
  source: string;
  sequence: number | null;
};

type Strategy = {
  id: number;
  name: string;
  description: string | null;
  status: "draft" | "active" | "paused" | "archived";
  created_at: string;
  updated_at: string;
};

type PasswordChangeResponse = {
  detail: string;
};

type PanelState = "loading" | "ready" | "unavailable";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const AUTH_SESSION_KEY = "xau-trading-session-v1";

type StoredAuthSession = {
  accessToken: string;
  expiresAt: number;
};

function readStoredAuthSession(): StoredAuthSession | null {
  try {
    const raw = window.sessionStorage.getItem(AUTH_SESSION_KEY);
    if (!raw) return null;

    const value: unknown = JSON.parse(raw);

    if (
      !isRecord(value) ||
      typeof value.accessToken !== "string" ||
      value.accessToken.trim() === "" ||
      typeof value.expiresAt !== "number" ||
      !Number.isFinite(value.expiresAt) ||
      value.expiresAt <= Date.now()
    ) {
      window.sessionStorage.removeItem(AUTH_SESSION_KEY);
      return null;
    }

    return {
      accessToken: value.accessToken,
      expiresAt: value.expiresAt,
    };
  } catch {
    return null;
  }
}

function writeStoredAuthSession(
  accessToken: string,
  expiresAt: number,
): boolean {
  try {
    window.sessionStorage.setItem(
      AUTH_SESSION_KEY,
      JSON.stringify({ accessToken, expiresAt }),
    );

    const stored = window.sessionStorage.getItem(AUTH_SESSION_KEY);
    if (!stored) return false;

    const parsed: unknown = JSON.parse(stored);
    return (
      isRecord(parsed) &&
      parsed.accessToken === accessToken &&
      parsed.expiresAt === expiresAt
    );
  } catch {
    return false;
  }
}

function clearStoredAuthSession(): void {
  try {
    window.sessionStorage.removeItem(AUTH_SESSION_KEY);
  } catch {
    // The in-memory session is still cleared if storage is unavailable.
  }
}

function isValidTimestamp(value: unknown): value is string {
  if (typeof value !== "string" || value.trim() === "") return false;

  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) && /(?:Z|[+-]\d{2}:\d{2})$/i.test(value);
}

function isValidAccount(value: unknown): value is Account {
  return (
    isRecord(value) &&
    Number.isInteger(value.id) &&
    Number(value.id) > 0 &&
    typeof value.name === "string" &&
    value.name.trim().length > 0 &&
    typeof value.currency === "string" &&
    /^[A-Z]{3}$/.test(value.currency) &&
    isValidTimestamp(value.created_at)
  );
}

function isValidMarketQuote(value: unknown): value is MarketQuote {
  if (!isRecord(value)) return false;

  const bid = Number(value.bid);
  const ask = Number(value.ask);

  return (
    Number.isInteger(value.id) &&
    Number(value.id) > 0 &&
    value.instrument === "XAUUSD" &&
    (typeof value.bid === "string" || typeof value.bid === "number") &&
    (typeof value.ask === "string" || typeof value.ask === "number") &&
    Number.isFinite(bid) &&
    Number.isFinite(ask) &&
    bid > 0 &&
    ask >= bid &&
    isValidTimestamp(value.timestamp) &&
    typeof value.source === "string" &&
    /^[A-Za-z0-9_.:-]{1,64}$/.test(value.source) &&
    (value.sequence === null ||
      (Number.isInteger(value.sequence) && Number(value.sequence) > 0))
  );
}

function isValidStrategy(value: unknown): value is Strategy {
  return (
    isRecord(value) &&
    Number.isInteger(value.id) &&
    Number(value.id) > 0 &&
    typeof value.name === "string" &&
    value.name.trim().length > 0 &&
    (typeof value.description === "string" || value.description === null) &&
    ["draft", "active", "paused", "archived"].includes(String(value.status)) &&
    isValidTimestamp(value.created_at) &&
    isValidTimestamp(value.updated_at)
  );
}

function formatPrice(value: string | number): string {
  const number = Number(value);
  return Number.isFinite(number)
    ? number.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 5,
      })
    : "—";
}

function formatTimestamp(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Timestamp unavailable"
    : date.toLocaleString();
}

const QUOTE_POLL_INTERVAL_MS = 1500;
const QUOTE_FRESH_MAX_AGE_MS = 15_000;

function formatQuoteAge(timestamp: string, nowMs: number): { label: string; fresh: boolean } {
  const ts = Date.parse(timestamp);
  if (!Number.isFinite(ts)) return { label: "Unknown", fresh: false };
  const ageMs = Math.max(0, nowMs - ts);
  const ageSec = Math.floor(ageMs / 1000);
  if (ageSec < 60) return { label: `${ageSec}s ago`, fresh: ageMs <= QUOTE_FRESH_MAX_AGE_MS };
  const ageMin = Math.floor(ageSec / 60);
  if (ageMin < 60) return { label: `${ageMin}m ago`, fresh: false };
  const ageHr = Math.floor(ageMin / 60);
  return { label: `${ageHr}h ago`, fresh: false };
}

function App() {
  const [initialSession] = useState<StoredAuthSession | null>(
    () => readStoredAuthSession(),
  );
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(
    () => initialSession?.accessToken ?? null,
  );
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [quote, setQuote] = useState<MarketQuote | null>(null);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [quoteState, setQuoteState] = useState<PanelState>("loading");
  const [strategyState, setStrategyState] = useState<PanelState>("loading");
  const [quoteError, setQuoteError] = useState("");
  const [strategyError, setStrategyError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [lastRefreshed, setLastRefreshed] = useState<number | null>(null);

  const [expiresAt, setExpiresAt] = useState<number | null>(
    () => initialSession?.expiresAt ?? null,
  );
  const [remainingSeconds, setRemainingSeconds] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [showPasswordChange, setShowPasswordChange] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordLoading, setPasswordLoading] = useState(false);
  const [passwordError, setPasswordError] = useState("");
  const [passwordNotice, setPasswordNotice] = useState("");
  const [activeNav, setActiveNav] = useState("overview");
  const [activeTimeframe, setActiveTimeframe] = useState("M15");
  const [clockNow, setClockNow] = useState(() => Date.now());
  const [chartRefreshNonce, setChartRefreshNonce] = useState(0);
  const [autoPoll, setAutoPoll] = useState(true);
  const [streamState, setStreamState] = useState<StreamConnectionState>("disconnected");
  const prevStreamStateRef = useRef<StreamConnectionState>("disconnected");

  useEffect(() => {
    initAudioUnlock();
  }, []);

  const tokenRef = useRef<string | null>(initialSession?.accessToken ?? null);
  const expiryRef = useRef<number | null>(initialSession?.expiresAt ?? null);
  const dashboardRequestIdRef = useRef(0);

  const endSession = useCallback((message = "") => {
    clearStoredAuthSession();
    tokenRef.current = null;
    expiryRef.current = null;
    dashboardRequestIdRef.current += 1;

    setRefreshing(false);
    setToken(null);
    setExpiresAt(null);
    setRemainingSeconds(0);
    setAccounts([]);
    setQuote(null);
    setStrategies([]);
    setQuoteState("loading");
    setStrategyState("loading");
    setQuoteError("");
    setStrategyError("");
    setLastRefreshed(null);
    setPassword("");
    setCurrentPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setShowPasswordChange(false);
    setPasswordError("");
    setPasswordNotice("");
    setNotice("");
    setError(message);
  }, []);

  const authenticatedFetch = useCallback(
    async (url: string, init: RequestInit = {}): Promise<Response> => {
      const activeToken = tokenRef.current;
      const activeExpiry = expiryRef.current;

      if (!activeToken) {
        throw new Error("Your session is no longer active. Please sign in again.");
      }

      if (activeExpiry === null || Date.now() >= activeExpiry) {
        if (tokenRef.current === activeToken) {
          endSession("Your session has expired. Please sign in again.");
        }
        throw new Error("Your session has expired. Please sign in again.");
      }

      const response = await fetch(url, {
        ...init,
        headers: {
          ...Object.fromEntries(new Headers(init.headers).entries()),
          Authorization: `Bearer ${activeToken}`,
        },
        credentials: "same-origin",
      });

      if (tokenRef.current !== activeToken) {
        throw new Error("Your session changed while the request was in progress.");
      }

      const currentExpiry = expiryRef.current;

      if (currentExpiry === null || Date.now() >= currentExpiry) {
        endSession("Your session has expired. Please sign in again.");
        throw new Error("Your session has expired. Please sign in again.");
      }

      if (response.status === 401) {
        endSession("Your session is no longer valid. Please sign in again.");
        throw new Error("Your session has expired or been revoked.");
      }

      return response;
    },
    [endSession],
  );

  const loadDashboardData = useCallback(async () => {
    const activeToken = tokenRef.current;
    if (!activeToken) return;

    const requestId = ++dashboardRequestIdRef.current;

    setRefreshing(true);
    setQuoteState("loading");
    setStrategyState("loading");
    setQuoteError("");
    setStrategyError("");

    const quoteRequest = async () => {
      const response = await authenticatedFetch(
        "/api/v1/market-data/quotes/latest?instrument=XAUUSD&source=mt5",
      );

      if (!response.ok) {
        throw new Error(`Market data request failed (HTTP ${response.status}).`);
      }

      const data: unknown = await response.json();

      if (data !== null && !isValidMarketQuote(data)) {
        throw new Error("The market data response was invalid.");
      }


      return data;
    };

    const strategyRequest = async () => {
      const response = await authenticatedFetch("/api/v1/strategies");

      if (!response.ok) {
        throw new Error(`Strategy request failed (HTTP ${response.status}).`);
      }

      const data: unknown = await response.json();

      if (!Array.isArray(data) || !data.every(isValidStrategy)) {
        throw new Error("The strategy response was invalid.");
      }

      return data;
    };

    const [quoteResult, strategyResult] = await Promise.allSettled([
      quoteRequest(),
      strategyRequest(),
    ]);

    if (
      tokenRef.current !== activeToken ||
      dashboardRequestIdRef.current !== requestId
    ) {
      return;
    }

    if (quoteResult.status === "fulfilled") {
      setQuote(quoteResult.value);
      setQuoteState("ready");
    } else {
      setQuote(null);
      setQuoteState("unavailable");
      setQuoteError(
        quoteResult.reason instanceof Error
          ? quoteResult.reason.message
          : "Market data is currently unavailable.",
      );
    }

    if (strategyResult.status === "fulfilled") {
      setStrategies(strategyResult.value);
      setStrategyState("ready");
    } else {
      setStrategies([]);
      setStrategyState("unavailable");
      setStrategyError(
        strategyResult.reason instanceof Error
          ? strategyResult.reason.message
          : "Strategy data is currently unavailable.",
      );
    }

    const now = Date.now();
    setLastRefreshed(now);
    setClockNow(now);
    setRefreshing(false);
  }, [authenticatedFetch]);

  useEffect(() => {
    if (!token) return;

    let cancelled = false;

    const run = async () => {
      await loadDashboardData();
      if (cancelled) return;
    };

    void run();

    return () => {
      cancelled = true;
      dashboardRequestIdRef.current += 1;
    };
  }, [token, loadDashboardData]);

  // Real-time SSE live stream for MT5 XAUUSD quotes & completed candles.
  useEffect(() => {
    if (!token || !autoPoll) {
      setStreamState("disconnected");
      return;
    }

    return startMarketDataStream({
      authenticatedFetch,
      instrument: "XAUUSD",
      source: "mt5",
      onStateChange: (nextState) => {
        const prevState = prevStreamStateRef.current;
        prevStreamStateRef.current = nextState;
        setStreamState(nextState);
        if (nextState === "streaming" && prevState !== "streaming") {
          playMt5Connect(readSoundEnabled());
          emitMt5Notification(
            "connect",
            "MT5 Live Stream Connected",
            "XAUUSD real-time quote & candle stream active.",
          );
        } else if (nextState === "reconnecting" && prevState === "streaming") {
          playMt5Disconnect(readSoundEnabled());
          emitMt5Notification(
            "disconnect",
            "MT5 Stream Interrupted",
            "Reconnecting automatically to MT5 feed...",
          );
        }
      },
      onQuote: (data) => {
        if (!isValidMarketQuote(data)) return;
        setQuote(data);
        setQuoteState("ready");
        setQuoteError("");
        const now = Date.now();
        setLastRefreshed(now);
        setClockNow(now);
      },
      onCandle: (payload) => {
        playMt5CandleClose(readSoundEnabled());
        const tf =
          isRecord(payload) && typeof payload.timeframe === "string"
            ? payload.timeframe.toUpperCase()
            : "MT5";
        const closeVal =
          isRecord(payload) && (typeof payload.close === "string" || typeof payload.close === "number")
            ? formatPrice(payload.close)
            : null;
        emitMt5Notification(
          "candle",
          `XAUUSD ${tf} Candle Closed`,
          closeVal ? `Completed bar synced at $${closeVal}.` : "New completed MT5 candle synced.",
        );
        setChartRefreshNonce((n) => n + 1);
      },
    });
  }, [token, autoPoll, authenticatedFetch]);

  // Fallback quote polling when SSE stream is not actively connected.
  useEffect(() => {
    if (!token || !autoPoll || streamState === "streaming") return;

    let cancelled = false;
    let timerId: number | null = null;
    let controller: AbortController | null = null;

    const scheduleNext = () => {
      if (cancelled) return;
      timerId = window.setTimeout(() => {
        void pollLatestQuote();
      }, QUOTE_POLL_INTERVAL_MS);
    };

    const pollLatestQuote = async () => {
      if (cancelled || !tokenRef.current) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") {
        scheduleNext();
        return;
      }

      controller = new AbortController();
      try {
        const response = await authenticatedFetch(
          "/api/v1/market-data/quotes/latest?instrument=XAUUSD&source=mt5",
          { signal: controller.signal },
        );

        if (cancelled) return;

        if (!response.ok) {
          setQuoteState("unavailable");
          setQuoteError(`Market data request failed (HTTP ${response.status}).`);
        } else {
          const data: unknown = await response.json();
          if (cancelled) return;

          if (data !== null && !isValidMarketQuote(data)) {
            setQuote(null);
            setQuoteState("unavailable");
            setQuoteError("The market data response was invalid.");
          } else {
            setQuote(data);
            setQuoteState("ready");
            setQuoteError("");
            setLastRefreshed(Date.now());
          }
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (tokenRef.current) {
          setQuoteState("unavailable");
          setQuoteError(
            err instanceof Error ? err.message : "Market data is currently unavailable.",
          );
        }
      } finally {
        controller = null;
        if (!cancelled) {
          setClockNow(Date.now());
          scheduleNext();
        }
      }
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible" && !cancelled) {
        if (timerId !== null) window.clearTimeout(timerId);
        void pollLatestQuote();
      }
    };

    scheduleNext();
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      cancelled = true;
      if (timerId !== null) window.clearTimeout(timerId);
      controller?.abort();
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [token, autoPoll, streamState, authenticatedFetch]);

  useEffect(() => {
    if (!token || !expiresAt) return;

    const updateCountdown = () => {
      const now = Date.now();
      const remaining = Math.max(0, Math.ceil((expiresAt - now) / 1000));
      setRemainingSeconds(remaining);
      setClockNow(now);

      if (remaining === 0) {
        endSession("Your session has expired. Please sign in again.");
      }
    };

    updateCountdown();
    const interval = window.setInterval(updateCountdown, 1000);

    return () => window.clearInterval(interval);
  }, [token, expiresAt, endSession]);

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);

    try {
      const response = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password }),
        credentials: "same-origin",
      });

      if (!response.ok) {
        if (response.status === 401) throw new Error("Invalid username or password.");
        if (response.status === 422) throw new Error("Please check your username and password.");
        throw new Error("Authentication service unavailable. Please try again.");
      }

      const data: unknown = await response.json();

      if (
        !isRecord(data) ||
        typeof data.access_token !== "string" ||
        data.access_token.trim() === "" ||
        typeof data.token_type !== "string" ||
        data.token_type.toLowerCase() !== "bearer" ||
        typeof data.expires_in !== "number" ||
        !Number.isFinite(data.expires_in) ||
        data.expires_in <= 0
      ) {
        throw new Error("The authentication service returned an invalid response.");
      }

      const accountResponse = await fetch("/api/v1/accounts", {
        headers: { Authorization: `Bearer ${data.access_token}` },
        credentials: "same-origin",
      });

      if (accountResponse.status === 401) {
        throw new Error("Your authentication could not be verified. Please sign in again.");
      }

      if (!accountResponse.ok) {
        throw new Error("Signed in, but account data could not be loaded.");
      }

      const accountData: unknown = await accountResponse.json();

      if (!Array.isArray(accountData) || !accountData.every(isValidAccount)) {
        throw new Error("Unexpected account data received from the server.");
      }

      const expiry = Date.now() + data.expires_in * 1000;
      if (!writeStoredAuthSession(data.access_token, expiry)) {
        clearStoredAuthSession();
        throw new Error(
          "Unable to save your sign-in session in this browser. Please enable session storage and try again.",
        );
      }

      tokenRef.current = data.access_token;
      expiryRef.current = expiry;

      setAccounts(accountData);
      setExpiresAt(expiry);
      setToken(data.access_token);
      setPassword("");
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  }

  async function handlePasswordChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPasswordError("");
    setPasswordNotice("");

    if (newPassword.length < 14) {
      setPasswordError("Your new password must contain at least 14 characters.");
      return;
    }

    if (newPassword !== confirmPassword) {
      setPasswordError("The new password and confirmation do not match.");
      return;
    }

    if (newPassword === currentPassword) {
      setPasswordError("Your new password must differ from your current password.");
      return;
    }

    setPasswordLoading(true);

    try {
      const response = await authenticatedFetch("/api/v1/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });

      if (!response.ok) {
        if (response.status === 400) throw new Error("Your current password is incorrect.");
        if (response.status === 409) throw new Error("Your credentials changed. Please sign in again.");
        if (response.status === 422) throw new Error("The new password does not meet the security requirements.");
        throw new Error("Password change failed. Please try again.");
      }

      // The server has confirmed success. End the old client session
      // before parsing the response body because the server may already
      // have invalidated the current token.
      endSession();
      setUsername("");

      let detail = "";
      try {
        const data = (await response.json()) as PasswordChangeResponse;
        detail = typeof data?.detail === "string" ? data.detail : "";
      } catch {
        // A malformed or empty success body must not preserve the old session.
      }

      setNotice(detail || "Password changed. Please sign in with your new password.");
    } catch (err) {
      if (tokenRef.current) {
        setPasswordError(
          err instanceof Error ? err.message : "An unexpected error occurred.",
        );
      } else {
        setPasswordNotice("Your session ended. Please sign in again.");
      }
    } finally {
      setPasswordLoading(false);
    }
  }

  function handleLogout() {
    if (token) {
      void Promise.resolve(
        fetch("/api/v1/auth/logout", {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
        }),
      ).catch(() => {});
    }
    endSession();
    setUsername("");
  }

  useEffect(() => {
    if (!token) return;
    const navOrder = ["overview", "market-data", "strategies", "signals", "research", "security"];
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      const idx = Number(event.key) - 1;
      if (Number.isInteger(idx) && idx >= 0 && idx < navOrder.length) {
        event.preventDefault();
        setActiveNav(navOrder[idx]);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [token]);

  if (token) {
    const minutes = Math.floor(remainingSeconds / 60);
    const seconds = remainingSeconds % 60;
    const spread =
      quote && Number.isFinite(Number(quote.ask) - Number(quote.bid))
        ? Number(quote.ask) - Number(quote.bid)
        : null;

    const activeStrategies = strategies.filter((item) => item.status === "active").length;
    const latestMid =
      quote && Number.isFinite(Number(quote.bid)) && Number.isFinite(Number(quote.ask))
        ? (Number(quote.bid) + Number(quote.ask)) / 2
        : null;
    const refreshedLabel =
      lastRefreshed !== null ? new Date(lastRefreshed).toLocaleTimeString() : "—";
    const quoteAge = quote ? formatQuoteAge(quote.timestamp, clockNow) : null;

    const navItems = [
      { id: "overview", href: "#overview", icon: "dashboard", label: "Overview", shortcut: "1" },
      { id: "market-data", href: "#market-data", icon: "candlestick_chart", label: "Market Terminal", shortcut: "2" },
      { id: "strategies", href: "#strategies", icon: "smart_toy", label: "Auto-Trade Bot", shortcut: "3" },
      { id: "signals", href: "#signal-history", icon: "work_outline", label: "Positions & Logs", shortcut: "4" },
      { id: "research", href: "#ai-research", icon: "auto_graph", label: "Strategy Studio", shortcut: "5" },
      { id: "security", href: "#security", icon: "settings", label: "Security", shortcut: "6" },
    ];

    const pageTitles: Record<string, { title: string; subtitle: string }> = {
      overview: {
        title: "Dashboard Overview",
        subtitle: "Live XAUUSD overview",
      },
      "market-data": {
        title: "Market Terminal",
        subtitle: "Live chart & tick feed",
      },
      strategies: {
        title: "Auto-Trade Bot",
        subtitle: "MT5 automated sessions",
      },
      signals: {
        title: "Positions & Logs",
        subtitle: "Open trades & history",
      },
      research: {
        title: "Strategy Studio",
        subtitle: "Explore, build & backtest",
      },
      security: {
        title: "Security",
        subtitle: "Password & session safety",
      },
    };
    const currentHeader = pageTitles[activeNav] ?? pageTitles.overview;

    const strategyStatusMeta = (status: Strategy["status"]) => {
      if (status === "active") return { label: "Active", dot: "ov-bg-positive", text: "ov-text-positive" };
      if (status === "paused") return { label: "Paused", dot: "ov-bg-warning", text: "ov-text-warning" };
      if (status === "draft") return { label: "Draft", dot: "ov-bg-secondary", text: "ov-text-secondary" };
      return { label: "Archived", dot: "ov-bg-secondary", text: "ov-text-secondary" };
    };

    return (
      <div className="ov-shell" id="Terminal-Shell">
        {/* LAYER: Sidebar (240px fixed, full height) */}
        <aside className="ov-sidebar" aria-label="Primary Navigation">
          <div>
            <a className="ov-brand aq-brand" href="/" aria-label="Aurelia Quant home">
              <div className="aq-brand-left">
                <div className="ov-brand-mark ov26-brand-mark">
                  <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                    <path d="M4 15L10 4L16 15H13.4L10 9L6.6 15H4Z" fill="#0B1017" />
                    <rect x="8.5" y="12.5" width="3" height="2.5" fill="#0B1017" />
                  </svg>
                </div>
                <div className="ov26-brand-copy">
                  <span className="ov-brand-name">Aurelia Quant</span>
                  <span className="ov26-brand-sub">Trade Smarter. Live Better.</span>
                </div>
              </div>
            </a>

            <nav aria-label="Workspace navigation" className="ov-nav">
              {navItems.map((item) => {
                const isActive = activeNav === item.id;
                return (
                  <a
                    key={item.id}
                    href={item.href}
                    aria-current={isActive ? "page" : undefined}
                    onClick={(event) => {
                      event.preventDefault();
                      setActiveNav(item.id);
                    }}
                    className={isActive ? "ov-nav-link active" : "ov-nav-link"}
                  >
                    <span className="material-symbols-outlined ov-icon-20" aria-hidden="true">
                      {item.icon}
                    </span>
                    <span>{item.label}</span>
                    <kbd className="ui-nav-kbd" aria-hidden="true" title={`Alt+${item.shortcut}`}>
                      {item.shortcut}
                    </kbd>
                  </a>
                );
              })}
            </nav>
          </div>

          <div className="ov-sidebar-footer aq-sidebar-footer">
            <div className="ov26-sidebar-quote">
              <div className="ov26-sq-top">
                <span className={`ov-dot ${quoteAge?.fresh ? "ov-bg-positive" : quote ? "ov-bg-warning" : "ov-bg-secondary"}`} />
                <span className="aq-engine-label">MT5 QUOTE FEED</span>
              </div>
              <div className="ov26-sq-pair">XAUUSD</div>
              <div className="ov26-sq-price">
                {latestMid !== null ? formatPrice(latestMid) : "—"}
              </div>
              <div className={`ov26-sq-sub ${quoteAge?.fresh ? "ov-text-positive" : "ov-text-warning"}`}>
                {quoteAge?.fresh
                  ? `▲ LIVE · ${spread !== null ? `±${formatPrice(spread)}` : "MT5"}`
                  : quote
                    ? `STALE · ${quoteAge?.label}`
                    : "OFFLINE"}
              </div>
              <svg className="ov26-sq-spark" viewBox="0 0 180 34" preserveAspectRatio="none" aria-hidden="true">
                <defs>
                  <linearGradient id="sqGoldGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#f5c65c" stopOpacity="0.32" />
                    <stop offset="100%" stopColor="#f5c65c" stopOpacity="0" />
                  </linearGradient>
                </defs>
                <path d="M0,28 L24,24 L48,26 L76,18 L104,20 L132,12 L156,14 L180,6 L180,34 L0,34 Z" fill="url(#sqGoldGrad)" />
                <path d="M0,28 L24,24 L48,26 L76,18 L104,20 L132,12 L156,14 L180,6" fill="none" stroke="#f5c65c" strokeWidth="1.8" />
              </svg>
            </div>

            <div role="status" className="ov-readonly-card">
              <span className="ov-readonly-icon">
                <span className="material-symbols-outlined ov-icon-16 ov-text-gold" aria-hidden="true">
                  lock
                </span>
              </span>
              <div className="ov-readonly-text">
                <span className="ov-body-medium ov-text-primary">User Session</span>
                <span className="ov-mono-xs ov-text-positive">SESSION ACTIVE</span>
                <span className="ov-mono-xs ov-text-secondary" aria-live="off">
                  {minutes}:{String(seconds).padStart(2, "0")} remaining
                </span>
                <div className="ui-session-bar" aria-hidden="true">
                  <div
                    className="ui-session-bar-fill"
                    style={{ width: `${Math.min(100, Math.max(0, (remainingSeconds / 900) * 100))}%` }}
                  />
                </div>
              </div>
            </div>
          </div>
        </aside>

        {/* MAIN CONTENT AREA */}
        <div className="ov-main-wrap" id="terminal-overview">
          {/* LAYER: Header (2026 Slim Top Bar) */}
          <header className="ov-header aq-header ov26-topbar">
            <div className="ov-header-left">
              <div className="ov-title-row">
                <span className="material-symbols-outlined ov26-header-icon" aria-hidden="true">bar_chart</span>
                <h1 className="ov-page-title">{currentHeader.title}</h1>
                <span className="ov26-demo-pill">
                  <span className="ov-dot ov-bg-gold" />
                  DEMO ACCOUNT
                </span>
              </div>
              <p className="ov-body-md ov-text-secondary">
                {currentHeader.subtitle}
              </p>
            </div>

            <div className="ov26-topbar-right">
              <div className="ov26-conn-chip" role="status">
                <span className={`ov-dot ${quoteAge?.fresh ? "ov-bg-positive" : quote ? "ov-bg-warning" : "ov-bg-secondary"}`} />
                <span className="ov-mono-xs ov-text-secondary">Market Connection</span>
                <span className={`ov26-feed-badge ${quoteAge?.fresh ? "is-live" : "is-stale"}`}>
                  {quoteAge?.fresh
                    ? streamState === "streaming"
                      ? "STREAMING"
                      : "LIVE FEED"
                    : quote
                      ? "STALE FEED"
                      : "OFFLINE"}
                </span>
              </div>

              <span className="ov26-update-chip">
                <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">schedule</span>
                <span>Last Update: {refreshedLabel}</span>
              </span>

              <button
                type="button"
                aria-label="Refresh data"
                title={refreshing ? "Refreshing..." : "Refresh MT5 data"}
                className="ov-icon-btn"
                onClick={() => {
                  setChartRefreshNonce((n) => n + 1);
                  void loadDashboardData();
                }}
                disabled={refreshing}
              >
                <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">
                  refresh
                </span>
              </button>

              <button
                type="button"
                className="ov-account-btn"
                onClick={handleLogout}
              >
                <span className="ov-avatar-circle" aria-hidden="true">AQ</span>
                <span className="ov-mono-xs">Sign out</span>
              </button>
            </div>
          </header>

          {/* PAGE VIEW: OVERVIEW (2026 Aurelia Quant 3D Glass Trading Overview) */}
          {activeNav === "overview" && (
            <TradingOverview2026
              authenticatedFetch={authenticatedFetch}
              accounts={accounts}
              quote={quote}
              quoteState={quoteState}
              quoteError={quoteError}
              quoteAge={quoteAge}
              latestMid={latestMid}
              spread={spread}
              strategies={strategies}
              strategyState={strategyState}
              strategyError={strategyError}
              activeStrategies={activeStrategies}
              activeTimeframe={activeTimeframe}
              autoPoll={autoPoll}
              setAutoPoll={setAutoPoll}
              refreshing={refreshing}
              refreshedLabel={refreshedLabel}
              chartRefreshNonce={chartRefreshNonce}
              onRefresh={() => {
                setChartRefreshNonce((n) => n + 1);
                void loadDashboardData();
              }}
              onNavigate={setActiveNav}
              onTimeframeChange={setActiveTimeframe}
            />
          )}

          {/* PAGE VIEW: MARKET DATA (Professional XAUUSD Market Data Terminal) */}
          {activeNav === "market-data" && (
            <main className="ov-page-stack" aria-label="Market data">
              <MarketDataTerminal
                authenticatedFetch={authenticatedFetch}
                quote={quote}
                quoteAge={quoteAge}
                refreshTrigger={chartRefreshNonce}
                onTimeframeChange={setActiveTimeframe}
              />
            </main>
          )}

          {/* PAGE VIEW: AUTO-TRADE BOT (Mode 2 Autonomous MT5 Session Manager) */}
          {activeNav === "strategies" && (
            <main className="ov-page-stack" aria-label="Auto-Trade Bot">
              <AiBotLiveStudio authenticatedFetch={authenticatedFetch} />
            </main>
          )}

          {/* PAGE VIEW: POSITIONS & LOGS (Real MT5 Broker Positions + Paper Ledger + Audit Traces) */}
          {activeNav === "signals" && (
            <main className="ov-page-stack" aria-label="Positions and execution logs">
              <PositionsLogsPage authenticatedFetch={authenticatedFetch} />
            </main>
          )}

          {/* PAGE VIEW: HISTORICAL LEDGERS (Strategy Registry, Versions & Stored Signals) */}
          {activeNav === "research" && (
            <main className="ov-page-stack" aria-label="Strategy workspace">
              <StrategyWorkspace
                strategies={strategies}
                strategyState={strategyState}
                strategyError={strategyError}
                authenticatedFetch={authenticatedFetch}
                onStrategiesChanged={loadDashboardData}
              />
            </main>
          )}

          {/* PAGE VIEW: ACCOUNT SECURITY */}
          {activeNav === "security" && (
            <main className="ov-page-stack" aria-label="Account security">
              <section className="ov-panel ov-security-panel" id="account-security">
                <div className="security-panel-heading">
                  <div>
                    <span className="ov-label-sm">ACCOUNT SECURITY</span>
                    <h2 className="ov-panel-title">Password management</h2>
                    <p className="ov-body-md ov-text-secondary">
                      Change your administrator password securely.
                    </p>
                  </div>
                  <button
                    className="secondary-button"
                    type="button"
                    onClick={() => {
                      setShowPasswordChange((value) => !value);
                      setPasswordError("");
                      setPasswordNotice("");
                    }}
                  >
                    {showPasswordChange ? "Cancel" : "Change password"}
                  </button>
                </div>

                {showPasswordChange && (
                  <form className="password-change-form" onSubmit={handlePasswordChange}>
                    <label htmlFor="current-password">Current password</label>
                    <input
                      id="current-password"
                      type="password"
                      autoComplete="current-password"
                      value={currentPassword}
                      onChange={(event) => setCurrentPassword(event.target.value)}
                      maxLength={128}
                      required
                      disabled={passwordLoading}
                    />
                    <label htmlFor="new-password">New password</label>
                    <input
                      id="new-password"
                      type="password"
                      autoComplete="new-password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.target.value)}
                      minLength={14}
                      maxLength={128}
                      required
                      disabled={passwordLoading}
                    />
                    <label htmlFor="confirm-password">Confirm new password</label>
                    <input
                      id="confirm-password"
                      type="password"
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(event) => setConfirmPassword(event.target.value)}
                      minLength={14}
                      maxLength={128}
                      required
                      disabled={passwordLoading}
                    />
                    <p className="password-hint">
                      Use at least 14 characters. Your current session will end after a successful change.
                    </p>
                    {passwordError && <div className="error-message" role="alert">{passwordError}</div>}
                    <button className="login-button password-submit" type="submit" disabled={passwordLoading}>
                      {passwordLoading ? "Updating password..." : "Update password"}
                    </button>
                  </form>
                )}
                {passwordNotice && <div className="success-message" role="status">{passwordNotice}</div>}
              </section>
            </main>
          )}
        </div>
        <Mt5Notifications />
      </div>
    );
  }

  return (
    <main className="login-layout login26-layout">
      <section className="login-visual login26-visual">
        <div className="login26-orb login26-orb-gold" aria-hidden="true" />
        <div className="login26-orb login26-orb-emerald" aria-hidden="true" />

        <div className="visual-content login26-content">
          <a className="ov-brand aq-brand login26-brand" href="/">
            <div className="aq-brand-left">
              <div className="ov-brand-mark ov26-brand-mark">
                <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                  <path d="M4 15L10 4L16 15H13.4L10 9L6.6 15H4Z" fill="#0B1017" />
                  <rect x="8.5" y="12.5" width="3" height="2.5" fill="#0B1017" />
                </svg>
              </div>
              <div className="ov26-brand-copy">
                <span className="ov-brand-name">Aurelia Quant</span>
                <span className="ov26-brand-sub">Trade Smarter. Live Better.</span>
              </div>
            </div>
          </a>

          <div className="visual-message login26-hero">
            <span className="ov26-demo-pill">
              <span className="ov-dot ov-bg-gold" />
              AURELIA QUANT · 2026
            </span>
            <h1>
              Smart Gold
              <br />
              <span className="login26-gold-gradient">Trading.</span>
            </h1>
            <p>
              Live XAUUSD feed, instant backtesting &amp; automated risk control.
            </p>

            {/* Nano Banana 3D Hero Illustration */}
            <div className="login26-hero-stage" aria-hidden="true">
              <img
                src="/hero-gold-vault-3d.jpg"
                alt=""
                className="login26-hero-img"
              />
              <div className="ui-login-pills login26-hero-pills">
                <span className="ui-login-pill">MT5 Live</span>
                <span className="ui-login-pill">Backtester</span>
                <span className="ui-login-pill">Risk Guard</span>
              </div>
            </div>
          </div>

          <div className="visual-bottom">
            <span className="visual-line" />
            <span>PRIVATE XAUUSD TERMINAL</span>
          </div>
        </div>
      </section>

      <section className="login-panel login26-panel">
        <div className="login-card login26-card">
          <div className="mobile-brand ov-brand aq-brand">
            <div className="aq-brand-left">
              <div className="ov-brand-mark ov26-brand-mark">
                <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                  <path d="M4 15L10 4L16 15H13.4L10 9L6.6 15H4Z" fill="#0B1017" />
                  <rect x="8.5" y="12.5" width="3" height="2.5" fill="#0B1017" />
                </svg>
              </div>
              <span className="ov-brand-name">Aurelia Quant</span>
            </div>
          </div>
          <span className="eyebrow">ADMINISTRATOR ACCESS</span>
          <h2><span className="login-title-accent">Aurelia</span> Quant</h2>
          <p className="login-subtitle">Sign in to your account</p>
          {notice && <div className="success-message" role="status">{notice}</div>}
          <form onSubmit={handleLogin} className="login-form">
            <label htmlFor="username">Username</label>
            <input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              placeholder="Enter your username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              maxLength={64}
              required
              disabled={loading}
            />
            <label htmlFor="password">Password</label>
            <div className="password-wrapper">
              <input
                id="password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                placeholder="Enter your password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                maxLength={128}
                required
                disabled={loading}
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? "HIDE" : "SHOW"}
              </button>
            </div>
            {error && <div className="error-message" role="alert">{error}</div>}
            <button
              className="login-button"
              type="submit"
              disabled={loading || !username.trim() || !password}
            >
              {loading ? "Authenticating..." : "Sign in"}
              {!loading && <span aria-hidden="true">→</span>}
            </button>
          </form>
          <div className="security-note">
            <span className="security-icon">◇</span>
            <span>Encrypted local session · Auto-expires.</span>
          </div>
        </div>
        <footer className="login-footer">
          AURELIA QUANT <span>·</span> PRIVATE XAUUSD INSTALLATION
        </footer>
      </section>
    </main>
  );
}

export default App;















