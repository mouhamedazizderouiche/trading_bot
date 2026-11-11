import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

type LoginResponse = {
  access_token: string;
  token_type: string;
  expires_in: number;
};

type Account = {
  id: number;
  name: string;
  currency: string;
};

type PasswordChangeResponse = {
  detail: string;
};

function App() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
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

  const tokenRef = useRef<string | null>(null);
  const expiryRef = useRef<number | null>(null);

  const endSession = useCallback((message = "") => {
    tokenRef.current = null;
    expiryRef.current = null;

    setToken(null);
    setExpiresAt(null);
    setRemainingSeconds(0);
    setAccounts([]);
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

      if (!activeToken) {
        throw new Error("Your session is no longer active. Please sign in again.");
      }

      const response = await fetch(url, {
        ...init,
        headers: {
          ...Object.fromEntries(new Headers(init.headers).entries()),
          Authorization: `Bearer ${activeToken}`,
        },
        credentials: "same-origin",
      });

      if (response.status === 401) {
        endSession("Your session is no longer valid. Please sign in again.");
        throw new Error("Your session has expired or been revoked.");
      }

      return response;
    },
    [endSession],
  );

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

      const data = (await response.json()) as LoginResponse;

      if (
        !data.access_token ||
        typeof data.token_type !== "string" ||
        data.token_type.toLowerCase() !== "bearer" ||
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

      const accountData = (await accountResponse.json()) as Account[];

      if (!Array.isArray(accountData)) {
        throw new Error("Unexpected account data received from the server.");
      }

      const expiry = Date.now() + data.expires_in * 1000;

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
        if (response.status === 400) {
          throw new Error("Your current password is incorrect.");
        }
        if (response.status === 409) {
          throw new Error("Your credentials changed. Please sign in again.");
        }
        if (response.status === 422) {
          throw new Error("The new password does not meet the security requirements.");
        }
        throw new Error("Password change failed. Please try again.");
      }

      const data = (await response.json()) as PasswordChangeResponse;

      endSession();
      setUsername("");
      setNotice(data.detail || "Password changed. Please sign in with your new password.");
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

    return (
      <main className="app-shell">
        <header className="topbar">
          <a className="brand" href="/" aria-label="XAU Trading home">
            <span className="brand-mark">X</span>
            <span>XAU<span className="brand-light">TRADING</span></span>
          </a>
          <div className="session-controls">
            <span className="session-indicator">
              <span className="online-dot" />
              SESSION ACTIVE
            </span>
            <span className="session-countdown" aria-live="off">
              {minutes}:{String(seconds).padStart(2, "0")}
            </span>
            <button className="logout-button" onClick={handleLogout}>
              Sign out
            </button>
          </div>
        </header>

        <section className="dashboard-content">
          <div className="welcome-block">
            <span className="eyebrow">PRIVATE TRADING ENVIRONMENT</span>
            <h1>Trading overview</h1>
            <p>Your authenticated workspace is ready.</p>
          </div>

          <div className="status-grid">
            <article className="status-card">
              <span className="card-label">PORTFOLIO ACCOUNTS</span>
              <strong className="card-value">{accounts.length}</strong>
              <span className="card-description">Configured accounts</span>
            </article>

            <article className="status-card">
              <span className="card-label">AUTHENTICATION</span>
              <strong className="card-value positive">Verified</strong>
              <span className="card-description">Administrator session</span>
            </article>

            <article className="status-card">
              <span className="card-label">TRADING ENGINE</span>
              <strong className="card-value">Inactive</strong>
              <span className="card-description">No automated trading enabled</span>
            </article>
          </div>

          <section className="workspace-panel">
            <div>
              <span className="eyebrow">NEXT DEVELOPMENT PHASE</span>
              <h2>Trading workspace</h2>
              <p>
                Portfolio analytics, XAU/USD market data, charts and
                strategy management will be introduced in subsequent stages.
              </p>
            </div>
            <div className="workspace-status">FOUNDATION READY</div>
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

                {passwordError && (
                  <div className="error-message" role="alert">{passwordError}</div>
                )}

                <button className="login-button password-submit" type="submit" disabled={passwordLoading}>
                  {passwordLoading ? "Updating password..." : "Update password"}
                </button>
              </form>
            )}
          </section>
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
          <p className="login-subtitle">
            Sign in to access your private trading workspace.
          </p>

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
              Sessions are temporary and held in memory.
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
