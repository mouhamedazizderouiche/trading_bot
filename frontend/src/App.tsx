import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import MarketDataTerminal from "./MarketDataTerminal";
import StrategyWorkspace from "./StrategyWorkspace";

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
  const [activeTab, setActiveTab] = useState<"overview" | "market-data">("overview");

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

    setLastRefreshed(Date.now());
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

  useEffect(() => {
    if (!token || !expiresAt) return;

    const updateCountdown = () => {
      const remaining = Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000));
      setRemainingSeconds(remaining);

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

    return (
      <main className="app-shell">
        <header className="topbar">
          <a className="brand" href="/" aria-label="XAU Trading home">
            <span className="brand-mark">X</span>
            <span>XAU<span className="brand-light">TRADING</span></span>
          </a>
          <nav className="topbar-nav" aria-label="Workspace views">
            <button
              type="button"
              className={`topbar-tab ${activeTab === "overview" ? "topbar-tab-active" : ""}`}
              aria-current={activeTab === "overview" ? "page" : undefined}
              onClick={() => setActiveTab("overview")}
            >
              Overview
            </button>
            <button
              type="button"
              className={`topbar-tab ${activeTab === "market-data" ? "topbar-tab-active" : ""}`}
              aria-current={activeTab === "market-data" ? "page" : undefined}
              onClick={() => setActiveTab("market-data")}
            >
              Market Data
            </button>
          </nav>
          <div className="session-controls">
            <span className="session-indicator">
              <span className="online-dot" />
              SESSION ACTIVE
            </span>
            <span className="session-countdown" aria-live="off">
              {minutes}:{String(seconds).padStart(2, "0")}
            </span>
            <button className="logout-button" onClick={handleLogout}>Sign out</button>
          </div>
        </header>

        <section className="dashboard-content">
          {activeTab === "market-data" ? (
            <MarketDataTerminal
              authenticatedFetch={authenticatedFetch}
              quote={quote}
              quoteAge={null}
              refreshTrigger={lastRefreshed ?? 0}
            />
          ) : (
            <>
          <div className="welcome-block">
            <span className="eyebrow">PRIVATE TRADING ENVIRONMENT</span>
            <div className="dashboard-heading-row">
              <div>
                <h1>Trading overview</h1>
                <p>Your authenticated workspace and system data at a glance.</p>
              </div>
              <button
                className="secondary-button refresh-button"
                type="button"
                onClick={() => void loadDashboardData()}
                disabled={refreshing}
              >
                {refreshing ? "Refreshing..." : "Refresh data"}
              </button>
            </div>
          </div>

          <div className="status-grid">
            <article className="status-card">
              <span className="card-label">PORTFOLIO ACCOUNTS</span>
              <strong className="card-value">{accounts.length}</strong>
              <span className="card-description">Configured portfolio accounts</span>
            </article>
            <article className="status-card">
              <span className="card-label">ACTIVE STRATEGIES</span>
              <strong className="card-value">{strategyState === "ready" ? activeStrategies : "—"}</strong>
              <span className="card-description">
                {strategyState === "ready" ? `${strategies.length} strategies registered` : "Strategy data not confirmed"}
              </span>
            </article>
            <article className="status-card">
              <span className="card-label">TRADING ENGINE</span>
              <strong className="card-value">Inactive</strong>
              <span className="card-description">Broker order execution is not enabled</span>
            </article>
          </div>

          <section className="data-grid" aria-label="Trading data">
            <article className="data-panel market-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">MARKET DATA</span>
                  <h2>XAU / USD</h2>
                </div>
                <span className="data-source">SOURCE: MT5</span>
              </div>

              {quoteState === "loading" && <p className="panel-message">Loading latest stored quote...</p>}
              {quoteState === "unavailable" && (
                <p className="panel-message panel-error" role="status">
                  {quoteError || "Market quote unavailable."}
                </p>
              )}
              {quoteState === "ready" && !quote && (
                <p className="panel-message">No stored XAUUSD quote is available.</p>
              )}
              {quoteState === "ready" && quote && (
                <>
                  <div className="quote-values">
                    <div>
                      <span className="quote-label">BID</span>
                      <strong>{formatPrice(quote.bid)}</strong>
                    </div>
                    <div>
                      <span className="quote-label">ASK</span>
                      <strong>{formatPrice(quote.ask)}</strong>
                    </div>
                  </div>
                  <div className="quote-meta">
                    <span>Spread: {spread === null ? "—" : formatPrice(spread)}</span>
                    <span>Source: {quote.source}</span>
                  </div>
                  <p className="quote-timestamp">Stored timestamp: {formatTimestamp(quote.timestamp)}</p>
                </>
              )}
              <p className="panel-footnote">Latest stored quote — not a guaranteed live price or executable trading price.</p>
            </article>

            <article className="data-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">PORTFOLIO</span>
                  <h2>Accounts</h2>
                </div>
                <span className="panel-count">{accounts.length}</span>
              </div>
              {accounts.length === 0 ? (
                <p className="panel-message">No portfolio accounts are configured.</p>
              ) : (
                <ul className="account-list">
                  {accounts.map((account) => (
                    <li key={account.id}>
                      <span className="account-avatar">{account.name.trim().charAt(0).toUpperCase() || "A"}</span>
                      <span className="account-details">
                        <strong>{account.name}</strong>
                        <small>Account #{account.id}</small>
                      </span>
                      <span className="account-currency">{account.currency}</span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="panel-footnote">Account configuration only. Balances and open positions are not displayed here.</p>
            </article>
</section>

          <StrategyWorkspace
            strategies={strategies}
            strategyState={strategyState}
            strategyError={strategyError}
            authenticatedFetch={authenticatedFetch}
            onStrategiesChanged={loadDashboardData}
          />

          <section className="workspace-panel">
            <div>
              <span className="eyebrow">EXECUTION STATUS</span>
              <h2>Trading engine disabled</h2>
              <p>
                Market data and strategy records are available for monitoring.
                Automated order placement remains disabled.
              </p>
            </div>
            <div className="workspace-status">EXECUTION OFF</div>
          </section>

          <section className="security-panel">
            <div className="security-panel-heading">
              <div>
                <span className="eyebrow">ACCOUNT SECURITY</span>
                <h2>Password management</h2>
                <p>Change your administrator password securely.</p>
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
          {lastRefreshed !== null && (
            <p className="last-refreshed">Dashboard data checked: {new Date(lastRefreshed).toLocaleTimeString()}</p>
          )}
            </>
          )}
        </section>

        <footer className="app-footer">
          <span>XAU TRADING PLATFORM</span>
          <span>Private installation · Local access</span>
        </footer>
      </main>
    );
  }

  return (
    <main className="login-layout">
      <section className="login-visual">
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
          <h2>Welcome back</h2>
          <p className="login-subtitle">Sign in to access your private trading workspace.</p>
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
              {loading ? "Authenticating..." : "Sign in to workspace"}
              {!loading && <span aria-hidden="true">→</span>}
            </button>
          </form>
          <div className="security-note">
            <span className="security-icon">◇</span>
            <span>
              Protected administrator access.
              This tab's session survives refresh and expires automatically.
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










