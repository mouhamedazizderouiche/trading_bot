import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import StrategyWorkspace from "./StrategyWorkspace";
import MarketChart from "./MarketChart";
import MarketDataTerminal from "./MarketDataTerminal";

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

const QUOTE_POLL_INTERVAL_MS = 3000;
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

  // Real-time MT5 XAUUSD quote polling (non-overlapping, pauses when tab is hidden).
  useEffect(() => {
    if (!token) return;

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
  }, [token, authenticatedFetch]);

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
    endSession();
    setUsername("");
  }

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
      { id: "overview", href: "#overview", icon: "dashboard", label: "Overview" },
      { id: "market-data", href: "#market-data", icon: "candlestick_chart", label: "Market Data" },
      { id: "strategies", href: "#strategies", icon: "account_tree", label: "Strategies" },
      { id: "signals", href: "#signal-history", icon: "receipt_long", label: "Signal History" },
      { id: "research", href: "#ai-research", icon: "history", label: "AI Research" },
      { id: "execution", href: "#execution-status", icon: "database", label: "Execution Status" },
      { id: "security", href: "#security", icon: "settings", label: "Security" },
    ];

    const pageTitles: Record<string, { title: string; subtitle: string }> = {
      overview: {
        title: "Trading overview",
        subtitle: "Institutional XAUUSD market research and strategy evaluation terminal",
      },
      "market-data": {
        title: "Market Data",
        subtitle: "Real-time MT5 XAUUSD quote feed and stored completed candle history",
      },
      strategies: {
        title: "Strategies",
        subtitle: "Configure, manage, and evaluate XAUUSD research strategies",
      },
      signals: {
        title: "Signal History",
        subtitle: "Recorded read-only strategy signals and evaluation logs",
      },
      research: {
        title: "AI Research",
        subtitle: "Out-of-sample walk-forward strategy research and evaluation",
      },
      execution: {
        title: "Execution Status",
        subtitle: "Read-only research guardrails and broker execution status",
      },
      security: {
        title: "Account Security",
        subtitle: "Administrator password management and active session controls",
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
            <a className="ov-brand" href="/" aria-label="Aurelia Quant home">
              <div className="ov-brand-mark">
                <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                  <path d="M4 15L10 4L16 15H13.4L10 9L6.6 15H4Z" fill="#0B1017" />
                  <rect x="8.5" y="12.5" width="3" height="2.5" fill="#0B1017" />
                </svg>
              </div>
              <span className="ov-brand-name">Aurelia Quant</span>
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
                  </a>
                );
              })}
            </nav>
          </div>

          <div className="ov-sidebar-footer">
            <div role="status" className="ov-readonly-card">
              <span className="ov-readonly-icon">
                <span className="material-symbols-outlined ov-icon-16 ov-text-gold" aria-hidden="true">
                  lock
                </span>
              </span>
              <div className="ov-readonly-text">
                <span className="ov-body-medium ov-text-primary">Demo · Read-only</span>
                <span className="ov-mono-xs ov-text-positive">SESSION ACTIVE</span>
                <span className="ov-mono-xs ov-text-secondary" aria-live="off">
                  {minutes}:{String(seconds).padStart(2, "0")} remaining
                </span>
              </div>
            </div>
          </div>
        </aside>

        {/* MAIN CONTENT AREA */}
        <div className="ov-main-wrap" id="terminal-overview">
          {/* LAYER: Header (Title + 3 Compact Top-Right Metric Pills + Actions) */}
          <header className="ov-header">
            <div className="ov-header-left">
              <div className="ov-title-row">
                <h1 className="ov-page-title">{currentHeader.title}</h1>
                <span className="ov-pair-chip">XAUUSD · {activeTimeframe}</span>
                <span role="status" className="ov-badge-muted">
                  {quoteAge ? (quoteAge.fresh ? `LIVE MT5 · ${quoteAge.label}` : `STALE · ${quoteAge.label}`) : "READ-ONLY"}
                </span>
              </div>
              <p className="ov-body-md ov-text-secondary">
                {currentHeader.subtitle}
              </p>
            </div>

            <div className="ov-header-right">
              <div className="ov-metric-pill">
                <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                  show_chart
                </span>
                <div className="ov-metric-pill-text">
                  <span className="ov-label-sm">LATEST PRICE</span>
                  <span className="ov-mono-md ov-text-primary">
                    {latestMid !== null ? formatPrice(latestMid) : "—"}
                  </span>
                </div>
              </div>

              <div className="ov-metric-pill">
                <span className="material-symbols-outlined ov-icon-18 ov-text-positive" aria-hidden="true">
                  trending_up
                </span>
                <div className="ov-metric-pill-text">
                  <span className="ov-label-sm">ACTIVE STRATEGIES</span>
                  <span className="ov-mono-md ov-text-positive">
                    {strategyState === "ready" ? `${activeStrategies} / ${strategies.length}` : "—"}
                  </span>
                </div>
              </div>

              <div className="ov-metric-pill">
                <span className="material-symbols-outlined ov-icon-18 ov-text-gold" aria-hidden="true">
                  swap_horiz
                </span>
                <div className="ov-metric-pill-text">
                  <span className="ov-label-sm">SPREAD</span>
                  <span className="ov-mono-md ov-text-gold">
                    {spread !== null ? `${formatPrice(spread)} pts` : "—"}
                  </span>
                </div>
              </div>

              <button
                type="button"
                aria-label="Refresh data"
                title={refreshing ? "Refreshing..." : "Refresh data"}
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

          {/* LAYER: Gold-Tinted Terminal Status Banner */}
          <section className="ov-status-banner" aria-label="Research terminal status">
            <div className="ov-banner-left">
              <div className="ov-banner-icon-box">
                <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
                  verified_user
                </span>
              </div>
              <div className="ov-banner-copy">
                <span className="ov-panel-title ov-text-gold">Read-Only Research Terminal</span>
                <span className="ov-body-md ov-text-secondary">
                  Stored market data · Strategy evaluation only · Order execution disabled
                </span>
              </div>
            </div>

            <div className="ov-banner-chips">
              <div className="ov-status-chip">
                <span className={`ov-dot ${quoteAge?.fresh ? "ov-bg-positive" : "ov-bg-warning"}`} />
                <span className="ov-mono-xs ov-text-primary">
                  {quoteState === "ready"
                    ? quote
                      ? `MT5 (${quote.source}) · ${quoteAge?.fresh ? "live" : `stale ${quoteAge?.label ?? ""}`}`
                      : "MT5 · no stored quote"
                    : quoteState === "unavailable"
                      ? "MT5 · unavailable"
                      : "MT5 · checking"}
                </span>
              </div>
              <div className="ov-status-chip">
                <span className="material-symbols-outlined ov-icon-16 ov-text-gold" aria-hidden="true">
                  shield
                </span>
                <span className="ov-mono-xs ov-text-gold">Execution: Disabled</span>
              </div>
              <div className="ov-status-chip">
                <span className="material-symbols-outlined ov-icon-16 ov-text-secondary" aria-hidden="true">
                  schedule
                </span>
                <span className="ov-mono-xs ov-text-secondary">
                  Checked {refreshedLabel}
                </span>
              </div>
            </div>
          </section>

          {/* PAGE VIEW: OVERVIEW (Clean home dashboard only) */}
          {activeNav === "overview" && (
          <main className="ov-workspace-grid" aria-label="Trading data">
            {/* LEFT COLUMN: Chart + Bottom 2-Column Sub-Grid */}
            <div className="ov-col-left">
              <MarketChart
                authenticatedFetch={authenticatedFetch}
                accountsCount={accounts.length}
                refreshTrigger={chartRefreshNonce}
                onTimeframeChange={setActiveTimeframe}
              />

              <div className="ov-subgrid">
                {/* Portfolio Accounts Panel */}
                <article className="ov-panel ov-panel-stretch" id="accounts-panel">
                  <header className="ov-panel-header">
                    <div className="ov-title-row">
                      <h2 className="ov-panel-title">Portfolio Accounts</h2>
                      <span className="ov-badge-muted">{accounts.length} CONFIGURED</span>
                    </div>
                    <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                      account_balance_wallet
                    </span>
                  </header>

                  {accounts.length === 0 ? (
                    <p className="ov-empty-msg">No portfolio accounts are configured.</p>
                  ) : (
                    <div className="ov-divider-list">
                      {accounts.map((account) => (
                        <div key={account.id} className="ov-list-row">
                          <div className="ov-list-row-left">
                            <span className="ov-acct-badge">
                              {account.name.trim().charAt(0).toUpperCase() || "A"}
                            </span>
                            <div className="ov-list-row-copy">
                              <span className="ov-body-medium ov-text-primary">{account.name}</span>
                              <span className="ov-mono-xs ov-text-secondary">Account #{account.id}</span>
                            </div>
                          </div>
                          <span className="ov-badge-muted">{account.currency}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  <p className="ov-panel-note">
                    Account configuration only. Balances and open positions are not displayed here.
                  </p>
                </article>

                {/* Data Integrity Panel */}
                <article className="ov-panel ov-panel-stretch" id="data-integrity">
                  <header className="ov-panel-header">
                    <div className="ov-title-row">
                      <h2 className="ov-panel-title">Data Integrity</h2>
                      <span className="ov-badge-muted">LIVE CHECK</span>
                    </div>
                    <button
                      type="button"
                      aria-label="Refresh feed status"
                      className="ov-ghost-icon-btn"
                      onClick={() => void loadDashboardData()}
                      disabled={refreshing}
                    >
                      <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">
                        refresh
                      </span>
                    </button>
                  </header>

                  <div className="ov-divider-list ov-divider-stretch">
                    <div className="ov-list-row">
                      <div className="ov-list-row-left">
                        <span
                          className={`material-symbols-outlined ov-icon-18 ${
                            quoteState === "unavailable"
                              ? "ov-text-negative"
                              : quoteAge?.fresh
                                ? "ov-text-positive"
                                : "ov-text-warning"
                          }`}
                          aria-hidden="true"
                        >
                          {quoteState === "unavailable"
                            ? "error"
                            : quoteAge?.fresh
                              ? "check_circle"
                              : "warning"}
                        </span>
                        <span className="ov-body-md ov-text-primary">Data source health</span>
                      </div>
                      <span
                        className={`ov-mono-sm ${
                          quoteState === "unavailable"
                            ? "ov-text-negative"
                            : quoteAge?.fresh
                              ? "ov-text-positive"
                              : "ov-text-warning"
                        }`}
                      >
                        {quoteState === "ready"
                          ? quote
                            ? quoteAge?.fresh
                              ? `MT5 (${quote.source}) · Live`
                              : `MT5 (${quote.source}) · Stale (${quoteAge?.label})`
                            : "No stored quote"
                          : quoteState === "unavailable"
                            ? "Unavailable"
                            : "Checking..."}
                      </span>
                    </div>

                    <div className="ov-list-row">
                      <div className="ov-list-row-left">
                        <span
                          className={`material-symbols-outlined ov-icon-18 ${
                            strategyState === "ready"
                              ? "ov-text-positive"
                              : strategyState === "unavailable"
                                ? "ov-text-negative"
                                : "ov-text-warning"
                          }`}
                          aria-hidden="true"
                        >
                          {strategyState === "ready"
                            ? "check_circle"
                            : strategyState === "unavailable"
                              ? "error"
                              : "schedule"}
                        </span>
                        <span className="ov-body-md ov-text-primary">Registered strategies</span>
                      </div>
                      <span
                        className={`ov-mono-sm ${
                          strategyState === "ready"
                            ? "ov-text-positive"
                            : strategyState === "unavailable"
                              ? "ov-text-negative"
                              : "ov-text-secondary"
                        }`}
                      >
                        {strategyState === "ready"
                          ? `${strategies.length} total (${activeStrategies} active)`
                          : strategyState === "unavailable"
                            ? "Unavailable"
                            : "Checking..."}
                      </span>
                    </div>

                    <div className="ov-list-row">
                      <div className="ov-list-row-left">
                        <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                          shield
                        </span>
                        <span className="ov-body-md ov-text-primary">Order execution</span>
                      </div>
                      <span className="ov-mono-sm ov-text-secondary">Disabled (Read-only)</span>
                    </div>

                    <div className="ov-list-row">
                      <div className="ov-list-row-left">
                        <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                          schedule
                        </span>
                        <span className="ov-body-md ov-text-primary">Last successful check</span>
                      </div>
                      <span className="ov-mono-sm ov-text-secondary">{refreshedLabel}</span>
                    </div>
                  </div>
                </article>
              </div>
            </div>

            {/* RIGHT COLUMN: Market Snapshot + Strategy Monitor */}
            <div className="ov-col-right">
              {/* Market Snapshot */}
              <article className="ov-panel ov-snapshot-panel" id="market-data">
                <header className="ov-panel-header">
                  <div className="ov-title-row">
                    <h2 className="ov-panel-title">Market Snapshot</h2>
                    <span className="ov-badge-muted">
                      {quote ? `SOURCE: ${quote.source.toUpperCase()}` : "MT5 FEED"}
                    </span>
                  </div>
                  <span className="material-symbols-outlined ov-icon-20 ov-text-gold" aria-hidden="true">
                    analytics
                  </span>
                </header>

                {quoteState === "loading" && (
                  <p className="ov-empty-msg">Loading latest stored quote...</p>
                )}
                {quoteState === "unavailable" && (
                  <p className="ov-empty-msg ov-text-negative" role="status">
                    {quoteError || "Market quote unavailable."}
                  </p>
                )}
                {quoteState === "ready" && !quote && (
                  <p className="ov-empty-msg">No stored XAUUSD quote is available.</p>
                )}

                <div className="ov-divider-list">
                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        trending_down
                      </span>
                      <span className="ov-body-md ov-text-secondary">Bid Price</span>
                    </div>
                    <span className="ov-mono-sm ov-text-primary">
                      {quote ? formatPrice(quote.bid) : "—"}
                    </span>
                  </div>

                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        trending_up
                      </span>
                      <span className="ov-body-md ov-text-secondary">Ask Price</span>
                    </div>
                    <span className="ov-mono-sm ov-text-primary">
                      {quote ? formatPrice(quote.ask) : "—"}
                    </span>
                  </div>

                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        swap_horiz
                      </span>
                      <span className="ov-body-md ov-text-secondary">Spread (Bid/Ask)</span>
                    </div>
                    <span className="ov-mono-sm ov-text-primary">
                      {spread !== null ? `${formatPrice(spread)} pts` : "—"}
                    </span>
                  </div>

                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        public
                      </span>
                      <span className="ov-body-md ov-text-secondary">Quote Source</span>
                    </div>
                    <span className="ov-mono-sm ov-text-primary">
                      {quote ? quote.source : "—"}
                    </span>
                  </div>

                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        schedule
                      </span>
                      <span className="ov-body-md ov-text-secondary">Stored Timestamp</span>
                    </div>
                    <span
                      className={`ov-mono-sm ${
                        quoteAge?.fresh
                          ? "ov-text-positive"
                          : quote
                            ? "ov-text-warning"
                            : "ov-text-secondary"
                      }`}
                    >
                      {quote ? `${formatTimestamp(quote.timestamp)} (${quoteAge?.label})` : "—"}
                    </span>
                  </div>

                  <div className="ov-list-row">
                    <div className="ov-list-row-left">
                      <span className="material-symbols-outlined ov-icon-18 ov-text-secondary" aria-hidden="true">
                        layers
                      </span>
                      <span className="ov-body-md ov-text-secondary">Active Timeframe</span>
                    </div>
                    <span className="ov-mono-sm ov-text-gold">{activeTimeframe}</span>
                  </div>
                </div>

                <div className="ov-readonly-strip">
                  <span className="material-symbols-outlined ov-icon-16" aria-hidden="true">
                    visibility
                  </span>
                  <span className="ov-mono-xs">STORED DATA · READ-ONLY MODE</span>
                </div>
              </article>

              {/* Strategy Monitor */}
              <article className="ov-panel ov-strategy-monitor">
                <header className="ov-panel-header">
                  <div className="ov-title-row">
                    <h2 className="ov-panel-title">Strategy Monitor</h2>
                    <span className="ov-badge-muted">
                      {strategyState === "ready" ? `${strategies.length} TOTAL` : "SYNCING"}
                    </span>
                  </div>
                  <a
                    href="#strategies"
                    aria-label="Open Strategies"
                    className="ov-ghost-icon-btn"
                    onClick={(event) => {
                      event.preventDefault();
                      setActiveNav("strategies");
                    }}
                  >
                    <span className="material-symbols-outlined ov-icon-18" aria-hidden="true">
                      open_in_new
                    </span>
                  </a>
                </header>

                {strategyState === "loading" && (
                  <p className="ov-empty-msg">Loading strategies...</p>
                )}
                {strategyState === "unavailable" && (
                  <p className="ov-empty-msg ov-text-negative" role="status">
                    {strategyError || "Strategy data is currently unavailable."}
                  </p>
                )}
                {strategyState === "ready" && strategies.length === 0 && (
                  <p className="ov-empty-msg">No strategies have been registered.</p>
                )}
                {strategyState === "ready" && strategies.length > 0 && (
                  <div className="ov-strategy-cards">
                    {strategies.slice(0, 4).map((strategy) => {
                      const meta = strategyStatusMeta(strategy.status);
                      return (
                        <div key={strategy.id} className="ov-strategy-item">
                          <div className="ov-list-row-left">
                            <span className={`ov-dot ${meta.dot}`} />
                            <div className="ov-list-row-copy">
                              <span className="ov-body-medium ov-text-primary">{strategy.name}</span>
                              <span className="ov-mono-xs ov-text-secondary">
                                Updated {formatTimestamp(strategy.updated_at)}
                              </span>
                            </div>
                          </div>
                          <span className={`ov-status-tag ${meta.text}`}>{meta.label}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </article>
            </div>
          </main>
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

          {/* PAGE VIEW: STRATEGIES / SIGNAL HISTORY / AI RESEARCH */}
          {(activeNav === "strategies" || activeNav === "signals" || activeNav === "research") && (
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

          {/* PAGE VIEW: EXECUTION STATUS */}
          {activeNav === "execution" && (
            <main className="ov-page-stack" aria-label="Execution status">
              <section className="ov-panel ov-exec-panel" id="execution-status">
                <div>
                  <span className="ov-label-sm">EXECUTION STATUS</span>
                  <h2 className="ov-panel-title">Trading engine disabled</h2>
                  <p className="ov-body-md ov-text-secondary">
                    Market data and strategy records are available for monitoring.
                    Automated order placement remains disabled.
                  </p>
                </div>
                <div className="workspace-status">EXECUTION OFF</div>
              </section>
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
      </div>
    );
  }

  return (
    <main className="login-layout">
      <section className="login-visual">
        <img
          src="/logo-cover.png"
          alt=""
          aria-hidden="true"
          style={{
            position: "absolute",
            top: "0",
            left: "0",
            width: "165px",
            height: "150px",
            objectFit: "cover",
            zIndex: 5,
            pointerEvents: "none"
          }}
        />
        <div className="visual-content">
          <a className="brand visual-brand" href="/">
            <span className="brand-mark">X</span>
            <span>XAU<span className="brand-light">TRADING</span></span>
          </a>
          <div className="visual-message">
            <span className="eyebrow">PRECISION · DISCIPLINE · CONTROL</span>
            <h1>Trade with<br />clarity.</h1>
            <p>
              Your private environment for portfolio management,
              market intelligence and disciplined trading.
            </p>
          </div>
          <div className="visual-bottom">
            <span className="visual-line" />
            <span>PRIVATE TRADING INFRASTRUCTURE</span>
          </div>
        </div>
      </section>

      <section className="login-panel">
        <div className="login-card">
          <div className="mobile-brand brand">
            <span className="brand-mark">X</span>
            <span>XAU<span className="brand-light">TRADING</span></span>
          </div>
          <span className="eyebrow">ADMINISTRATOR ACCESS</span>
          <h2><span className="login-title-accent">AI</span> Trading</h2>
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
            <span>
              Your account is protected with advanced
              security and encryption. Your session expires automatically.
            </span>
          </div>
        </div>
        <footer className="login-footer">
          XAU TRADING PLATFORM <span>·</span> PRIVATE INSTALLATION
        </footer>
      </section>
    </main>
  );
}

export default App;















