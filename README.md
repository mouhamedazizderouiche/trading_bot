# XAUUSD Automated Trading Platform — Buyer Installation Guide (RC1)

A **locally installed, self-hosted** Gold (`XAUUSD`) trading dashboard and automated MetaTrader 5 (MT5) execution platform designed to run on a single customer's Windows PC or Windows VPS alongside their own MetaTrader 5 terminal.

---

## 1. System Requirements

- **Operating System:** Windows 10 (64-bit, build 19041+) / Windows 11 / Windows Server 2019+
- **Hardware:** 4+ CPU cores, 8 GB RAM minimum (16 GB recommended), 10 GB free disk space
- **Required Software:**
  1. **Docker Desktop for Windows** (with WSL 2 backend enabled)
  2. **MetaTrader 5 (64-bit)** desktop terminal
  3. **Python 3.11 or 3.12** (64-bit) with *"Add Python to PATH"* enabled
- **Network:** Stable internet connection to your MT5 broker server. All web/API traffic stays on `127.0.0.1` (localhost) by default.

---

## 2. Windows Installation

1. Extract the release archive (`xau-trading-platform-rc1.zip`) into a clean local folder with no spaces, e.g. `C:\xau-trading-platform\`.
2. *(Optional)* Verify file integrity against `RC1_SHA256_MANIFEST.txt` using PowerShell:
   ```powershell
   Get-FileHash -Algorithm SHA256 .\xau-trading-platform-rc1.zip
   ```
3. Install **Python 3.11+** from https://www.python.org/downloads/ and check **Add python.exe to PATH**.

---

## 3. Docker Desktop Setup

1. Install **Docker Desktop** from https://www.docker.com/products/docker-desktop/.
2. Launch Docker Desktop and wait until the status indicator in the bottom-left corner shows **Engine running** (green).
3. Verify in PowerShell:
   ```powershell
   docker info
   ```

---

## 4. MetaTrader 5 Installation

1. Download and install **MetaTrader 5** from your broker (or MetaQuotes).
2. MetaTrader 5 can be installed in any folder — the bridge attaches automatically to whichever MT5 terminal is currently open.

---

## 5. MT5 Demo Account Connection (Required First Step)

1. Open MetaTrader 5 and open/log into a **Demo Hedging** account.
   - **Important:** **Netting** accounts are refused by design (`margin_mode` must be `hedging`).
   - Close any manually opened `XAUUSD` / `GOLD` positions before starting an autonomous session.
2. Add your broker's Gold symbol (`XAUUSD`, `XAUUSD.s`, `XAUUSDm`, `GOLD`, etc.) to **Market Watch** (`Ctrl+M` → right-click → *Show*).
3. Enable **Algo Trading**:
   - Click the **Algo Trading** button on the top toolbar so it turns **green**, **AND**
   - Verify **Tools → Options → Expert Advisors → Allow algorithmic trading** is checked.
4. *(Broker Timezone)* By default the bridge converts MT5 server timestamps using `Europe/Nicosia` (EET/EEST, EU DST — used by MetaQuotes-Demo). If your broker uses US DST or UTC, add `MT5_SERVER_TZ=EET_US_DST` or `MT5_SERVER_TZ=UTC` (or `MT5_SERVER_TZ=AUTO`) to your local `.env` file before starting the bridge.

---

## 6. First Application Startup

1. Ensure **Docker Desktop** is running and **MetaTrader 5** is open and logged into your **Hedging Demo** account.
2. Double-click **`start_bot.bat`** in the installation folder.
3. On first launch, `start_bot.bat` will automatically:
   - Generate a private `.env` file with fresh cryptographically random secrets (`POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `MT5_BRIDGE_TOKEN`) and restrict Windows file permissions (`icacls`) to your Windows user. **Existing `.env` files are never overwritten.**
   - Build and start PostgreSQL, the FastAPI backend, and the React frontend via Docker Compose.
   - Wait for PostgreSQL and run database migrations (`alembic upgrade head`). If migrations fail, startup aborts safely.
   - Launch the **one-time Administrator Setup** (`bootstrap_admin`) if no administrator exists yet.
   - Verify both the Backend (`/health`) and Frontend (`http://localhost:5173`) respond HTTP 200.
   - Create `tools\mt5_bridge\.venv`, install `MetaTrader5`, start the **XAU MT5 Auto-Bridge** window, and report whether MT5 is **connected** or **disconnected**.

---

## 7. Login Instructions

1. During first startup, `start_bot.bat` prompts you in the terminal to create your single local administrator account:
   - Type `trading` to confirm the local database.
   - Enter your chosen username and a strong password (**14–128 characters**, different from username; input is hidden).
   - *(If you skipped this step, run `docker compose exec backend python -m app.domains.authentication.bootstrap_admin` manually at any time.)*
2. Open **`http://localhost:5173`** and sign in with your administrator credentials.
3. Confirm the top bar displays **`XAUUSD LIVE`** and **`MT5 feed live`**.
4. Clicking **Sign out** invalidates your active JWT token on the server immediately (`POST /api/v1/auth/logout`).

---

## 8. Connection Troubleshooting

| Symptom | Cause | Resolution |
|---|---|---|
| `Application started with MT5 DISCONNECTED` | MetaTrader 5 was not open when `start_bot.bat` ran. | Open MT5, log into your Hedging Demo account, and enable Algo Trading. The bridge attaches automatically. |
| `MT5 bridge is offline or stale (> 60s)` | Bridge window closed, MT5 disconnected, or Windows clock drifted. | Check the `XAU MT5 Auto-Bridge` console window and ensure Windows automatic time sync is enabled. |
| Order rejected with `retcode 10027` | `AutoTrading disabled by client` in MT5. | Click **Algo Trading** on the MT5 toolbar so it turns green. |
| `Unsupported MT5 margin mode` | Connected account is Netting (or unverified). | Switch to a **Hedging** MT5 account. |
| `Found existing open XAUUSD position(s)` | Manual/foreign Gold position is open in MT5. | Close open `XAUUSD`/`GOLD` positions in MT5 before starting a session. |
| Entries skipped during `21:00–23:00 UTC` or high spread | Built-in **Rollover Guard** (`21:00–23:00 UTC`) or **Spread Guard** (`> $0.60`). | Normal safety behavior protecting against rollover and news spread spikes. |

---

## 9. Safe Shutdown

1. If an autonomous session is active in the dashboard, click **Stop Bot (Close All)** (or **Emergency Stop**) first and wait until the session shows **`COMPLETED`** with `0` open MT5 positions.
2. Double-click **`stop_bot.bat`**. This stops only `mt5_auto_bridge.py` (leaving any unrelated Python processes untouched) and runs `docker compose down`, preserving your PostgreSQL data volume and `.env` file.

---

## 10. Application Updates

1. Stop all active sessions and run `stop_bot.bat`.
2. Back up your `.env` file and PostgreSQL database (Section 11).
3. Extract the new release files over the installation directory (**do NOT overwrite your `.env` file**).
4. Run `start_bot.bat` — Docker rebuilds updated images and runs `alembic upgrade head` automatically.

---

## 11. Backup and Recovery

- **Backup PostgreSQL database:**
  ```powershell
  docker compose exec -T db pg_dump -U trading -d trading -Fc > backup_trading.dump
  ```
- **Restore PostgreSQL database:**
  ```powershell
  Get-Content -Encoding Byte backup_trading.dump | docker compose exec -T db pg_restore -U trading -d trading --clean --if-exists
  ```
- Keep a secure offline copy of your `.env` file (especially `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, and `MT5_BRIDGE_TOKEN`).

---

## 12. Uninstallation

1. Close all open MT5 positions and run `stop_bot.bat`.
2. To permanently remove Docker containers and local database volumes:
   ```powershell
   docker compose down -v
   ```
3. Delete the installation folder (`C:\xau-trading-platform\`).

---

## 13. Security Considerations

- **Local Single-Customer Architecture:** This package is designed strictly for **single-customer local self-hosting** on `127.0.0.1` (localhost). It uses a single local administrator (`admin_credentials.id = 1`) and a single local `MT5_BRIDGE_TOKEN`.
- **Not a Multi-Tenant SaaS:** Do **not** expose ports `8000`, `5173`, or `5433` directly to the public internet or share one installation among multiple customers. Hosted multi-customer deployment requires TLS/HTTPS termination, per-tenant database isolation, per-bridge credentials, and application-layer rate limiting.
- **Secret Hygiene:** Never share your `.env` file, MT5 investor/master passwords, or database dumps.

---

## 14. Trading Risk Disclosure

- **No Guarantee of Profits:** Automated trading software **does not guarantee profits** and can incur rapid, substantial losses—including the loss of your entire session budget or broker account equity.
- **Historical Performance Is Not Predictive:** Past backtest or simulation results do not predict or guarantee future live performance.
- **Built-In Strategy Status:** The built-in M5/M15 intraday execution strategy included in this release is **not proven profitable** in historical testing (`PF < 1.0` on historical MT5 data) and is provided solely as a baseline execution framework for demo evaluation.
- **Demo Testing Required:** You **must** test the software thoroughly on a **MetaTrader 5 Demo account** before ever considering real funds.
- **Broker Execution Conditions Vary:** Live spreads, slippage, swaps, liquidity, requotes, and broker server timezones vary significantly across brokers and market regimes.
- **Customer Responsibility:** You remain solely responsible for configuring risk limits, monitoring your MetaTrader 5 terminal, understanding leveraged CFD/Gold trading risks, and complying with applicable laws in your jurisdiction.
