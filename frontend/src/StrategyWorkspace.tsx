import { FormEvent, useCallback, useEffect, useState } from "react";
import StrategyStudio, { type StrategyRules } from "./StrategyStudio";

type StrategyStatus = "draft" | "active" | "paused" | "archived";

type Strategy = {
  id: number;
  name: string;
  description: string | null;
  status: StrategyStatus;
  created_at: string;
  updated_at: string;
};

type StrategyVersion = {
  id: number;
  strategy_id: number;
  version: number;
  instrument: string;
  timeframe: string;
  configuration: Record<string, unknown> & {
    type: string;
    fast_period?: number;
    slow_period?: number;
  };
  created_at: string;
};

function requiredCandlesForConfig(config: Record<string, unknown>): number {
  const t = String(config.type ?? "");
  if (t === "moving_average_crossover") {
    return Number(config.slow_period ?? 30) + 1;
  }
  if (t === "gold_volume_profile") {
    return Math.max(
      Number(config.lookback_bars ?? 48) + 2,
      Number(config.rsi_period ?? 14) + 2,
      Number(config.atr_period ?? 14) + 2,
    );
  }
  if (t === "engulfing_trap") {
    return Math.max(
      Number(config.swing_lookback ?? 12) + 3,
      Number(config.volume_lookback ?? 10) + 2,
      Number(config.atr_period ?? 14) + 2,
    );
  }
  if (t === "ema_rsi_atr") {
    return Math.max(
      Number(config.slow_ema ?? 50) + 2,
      Number(config.rsi_period ?? 14) + 2,
      Number(config.atr_period ?? 14) + 2,
    );
  }
  if (t === "supertrend_momentum") {
    return Math.max(
      Number(config.trend_ema_period ?? 80) + 2,
      Number(config.atr_period ?? 10) + 3,
    );
  }
  return 31;
}

function summarizeConfig(config: Record<string, unknown>): string {
  const t = String(config.type ?? "");
  if (t === "moving_average_crossover") {
    return `SMA ${config.fast_period}/${config.slow_period}`;
  }
  if (t === "gold_volume_profile") {
    return `Volume Profile (${config.lookback_bars}b · ${config.risk_reward}R)`;
  }
  if (t === "engulfing_trap") {
    return `Engulfing Trap (${config.swing_lookback}b swing · ${config.risk_reward}R)`;
  }
  if (t === "ema_rsi_atr") {
    return `EMA ${config.fast_ema}/${config.slow_ema} + RSI(${config.rsi_period})`;
  }
  if (t === "supertrend_momentum") {
    return `SuperTrend(${config.atr_period}, ${config.atr_multiplier}x)`;
  }
  return t || "custom";
}

type StrategySignal = {
  id: number;
  strategy_version_id: number;
  candle_id: number;
  action: "BUY" | "SELL" | "HOLD";
  fast_sma: string;
  slow_sma: string;
  previous_fast_sma: string;
  previous_slow_sma: string;
  evaluated_at: string;
  reason: string;
  created_at: string;
};

type CandleSource = {
  source: string;
  candle_count: number;
  latest_candle_at: string | null;
};

type Props = {
  strategies: Strategy[];
  strategyState: "loading" | "ready" | "unavailable";
  strategyError: string;
  authenticatedFetch: (url: string, init?: RequestInit) => Promise<Response>;
  onStrategiesChanged: () => Promise<void>;
};

const TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];

async function readError(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();

    if (
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof body.detail === "string"
    ) {
      return body.detail;
    }
  } catch {
    // Use the HTTP status when the response has no readable detail.
  }

  return `Request failed (HTTP ${response.status}).`;
}

function dateLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

export default function StrategyWorkspace({
  strategies,
  strategyState,
  strategyError,
  authenticatedFetch,
  onStrategiesChanged,
}: Props) {
  const [workspaceTab, setWorkspaceTab] = useState<"vault" | "discovery" | "builder">("discovery");
  const [draftTemplate, setDraftTemplate] = useState<{
    name: string;
    description: string;
    timeframe: string;
    configuration: Record<string, unknown>;
    rules: StrategyRules;
  } | null>(null);

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [signals, setSignals] = useState<StrategySignal[]>([]);
  const [sources, setSources] = useState<CandleSource[]>([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [sourceLoading, setSourceLoading] = useState(false);

  const [detailsLoading, setDetailsLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [name, setName] = useState("S1 - SMA 10/30 Research Baseline");
  const [description, setDescription] = useState("Offline research baseline for XAUUSD M5. SMA 10/30 crossover using completed candles only. Signals are research records, not trade instructions or broker orders.");
  const [showCreateForm, setShowCreateForm] = useState(false);

  const [instrument, setInstrument] = useState("XAUUSD");
  const [timeframe, setTimeframe] = useState("M5");
  const [fastPeriod, setFastPeriod] = useState("10");
  const [slowPeriod, setSlowPeriod] = useState("30");
  const [showVersionForm, setShowVersionForm] = useState(false);

  const selectedStrategy =
    strategies.find((item) => item.id === selectedId) ?? null;

  useEffect(() => {
    if (strategyState !== "ready") return;

    setSelectedId((current) => {
      if (current !== null && strategies.some((item) => item.id === current)) {
        return current;
      }

      return strategies.length > 0 ? strategies[0].id : null;
    });
  }, [strategies, strategyState]);

  const loadDetails = useCallback(async (strategyId: number) => {
    setDetailsLoading(true);
    setError("");
    setVersions([]);
    setSignals([]);
    setSelectedVersion(null);

    try {
      const response = await authenticatedFetch(
        `/api/v1/strategies/${strategyId}/versions`,
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      const data: unknown = await response.json();

      if (!Array.isArray(data)) {
        throw new Error("Invalid strategy versions returned by the server.");
      }

      const items = data as StrategyVersion[];
      setVersions(items);

      if (items.length > 0) {
        setSelectedVersion(items[items.length - 1].version);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load versions.");
    } finally {
      setDetailsLoading(false);
    }
  }, [authenticatedFetch]);

  const loadSignals = useCallback(async (strategyId: number) => {
    try {
      const response = await authenticatedFetch(
        `/api/v1/strategies/${strategyId}/signals?limit=50&offset=0`,
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      const data: unknown = await response.json();

      if (!Array.isArray(data)) {
        throw new Error("Invalid signal history returned by the server.");
      }

      setSignals(data as StrategySignal[]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load signals.");
    }
  }, [authenticatedFetch]);

  const loadCandleSources = useCallback(async (version: StrategyVersion) => {
    setSourceLoading(true);
    setSources([]);
    setSelectedSource("");

    try {
      const requiredCandles = requiredCandlesForConfig(version.configuration);
      const params = new URLSearchParams({
        instrument: version.instrument,
        timeframe: version.timeframe,
        min_candles: String(requiredCandles),
      });

      const response = await authenticatedFetch(
        `/api/v1/market-data/sources?${params.toString()}`,
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      const data: unknown = await response.json();

      if (!Array.isArray(data)) {
        throw new Error("Invalid candle sources returned by the server.");
      }

      const items = data as CandleSource[];
      setSources(items);
      setSelectedSource(items[0]?.source ?? "");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not load candle sources.",
      );
    } finally {
      setSourceLoading(false);
    }
  }, [authenticatedFetch]);

  useEffect(() => {
    if (selectedVersion === null) {
      setSources([]);
      setSelectedSource("");
      return;
    }

    const version = versions.find(
      (item) => item.version === selectedVersion,
    );

    if (version) {
      void loadCandleSources(version);
    }
  }, [selectedVersion, versions, loadCandleSources]);

  useEffect(() => {
    const selectedExists =
      selectedId !== null &&
      strategies.some((item) => item.id === selectedId);

    if (strategyState === "ready" && selectedExists) {
      void loadDetails(selectedId);
      void loadSignals(selectedId);
    } else {
      setVersions([]);
      setSignals([]);
      setSelectedVersion(null);
    }
  }, [
    selectedId,
    strategies,
    strategyState,
    loadDetails,
    loadSignals,
  ]);

  async function createStrategy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");

    try {
      const response = await authenticatedFetch("/api/v1/strategies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim() || null,
        }),
      });

      if (!response.ok) throw new Error(await readError(response));

      const created = (await response.json()) as Strategy;

      await onStrategiesChanged();
      setSelectedId(created.id);
      setName("");
      setDescription("");
      setShowCreateForm(false);
      setNotice("Strategy created successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create strategy.");
    } finally {
      setSaving(false);
    }
  }

  async function createVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!selectedStrategy || selectedStrategy.status === "archived") return;

    const fast = Number(fastPeriod);
    const slow = Number(slowPeriod);

    if (
      !Number.isInteger(fast) ||
      !Number.isInteger(slow) ||
      fast < 1 ||
      slow > 10000 ||
      fast >= slow
    ) {
      setError("Periods must be integers from 1 to 10000, with fast smaller than slow.");
      return;
    }

    setSaving(true);
    setError("");
    setNotice("");

    try {
      const response = await authenticatedFetch(
        `/api/v1/strategies/${selectedStrategy.id}/versions`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            instrument: instrument.trim().toUpperCase(),
            timeframe,
            configuration: {
              type: "moving_average_crossover",
              fast_period: fast,
              slow_period: slow,
            },
          }),
        },
      );

      if (!response.ok) throw new Error(await readError(response));

      await loadDetails(selectedStrategy.id);
      setShowVersionForm(false);
      setNotice("Strategy version created successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create version.");
    } finally {
      setSaving(false);
    }
  }

  async function changeStatus(status: StrategyStatus) {
    if (!selectedStrategy) return;

    setSaving(true);
    setError("");
    setNotice("");

    try {
      const response = await authenticatedFetch(
        `/api/v1/strategies/${selectedStrategy.id}/status`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status }),
        },
      );

      if (!response.ok) throw new Error(await readError(response));

      await onStrategiesChanged();
      setNotice(`Strategy status changed to ${status}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update status.");
    } finally {
      setSaving(false);
    }
  }

  async function evaluateSelectedVersion() {
    if (!selectedStrategy || selectedVersion === null || !selectedSource) {
      return;
    }

    if (selectedStrategy.status !== "active") {
      setError("Only active strategies can be evaluated.");
      return;
    }

    setSaving(true);
    setError("");
    setNotice("");

    try {
      const response = await authenticatedFetch(
        `/api/v1/strategies/${selectedStrategy.id}/versions/${selectedVersion}/evaluate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source: selectedSource }),
        },
      );

      if (!response.ok) {
        throw new Error(await readError(response));
      }

      await loadSignals(selectedStrategy.id);
      setNotice("Evaluation completed. Signal history has been refreshed.");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Strategy evaluation failed.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function refreshWorkspace() {
    setError("");
    setNotice("");

    try {
      await onStrategiesChanged();
      setNotice("Strategy workspace refreshed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Refresh failed.");
    }
  }

  const canCreateVersion =
    selectedStrategy !== null && selectedStrategy.status !== "archived";

  return (
    <section className="strategy-workspace aurelia-strategy-panel" id="strategy-lab" aria-label="Strategy workspace">
      <div className="strategy-workspace-heading studio26-hero">
        <div className="ov26-studio-title">
          <img src="/ai-strategy-3d.jpg" alt="" className="ov26-studio-3d-thumb" aria-hidden="true" />
          <div>
            <div className="bot26-title-line">
              <h2>Strategy Studio</h2>
              <span className="ov26-demo-pill">XAUUSD · 2026</span>
              <span className="bot26-mini-pill is-ok" style={{ marginLeft: 0 }}>
                {strategies.length} in Vault
              </span>
            </div>
            <p>Explore backtested Gold strategies, build rules &amp; run instant replays.</p>
          </div>
        </div>

        <div className="strategy-workspace-actions">
          <div className="cs-subnav" role="tablist" aria-label="Strategy studio views">
            <button
              type="button"
              role="tab"
              aria-selected={workspaceTab === "discovery"}
              className={`cs-subnav-btn ${workspaceTab === "discovery" ? "is-active" : ""}`}
              onClick={() => setWorkspaceTab("discovery")}
            >
              Discovery
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={workspaceTab === "builder"}
              className={`cs-subnav-btn ${workspaceTab === "builder" ? "is-active" : ""}`}
              onClick={() => setWorkspaceTab("builder")}
            >
              Build &amp; Backtest
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={workspaceTab === "vault"}
              className={`cs-subnav-btn ${workspaceTab === "vault" ? "is-active" : ""}`}
              onClick={() => setWorkspaceTab("vault")}
            >
              My Vault ({strategies.length})
            </button>
          </div>
          <button
            type="button"
            className="login-button"
            onClick={() => {
              setWorkspaceTab("builder");
              setError("");
              setNotice("");
            }}
          >
            + New Strategy
          </button>
          <button
            type="button"
            className="secondary-button"
            onClick={() => void refreshWorkspace()}
            disabled={strategyState === "loading" || saving}
          >
            Refresh
          </button>
        </div>
      </div>

      {workspaceTab !== "vault" ? (
        <StrategyStudio
          mode={workspaceTab}
          authenticatedFetch={authenticatedFetch}
          draftTemplate={draftTemplate}
          onSelectTemplate={setDraftTemplate}
          onSwitchToBuilder={() => setWorkspaceTab("builder")}
          onSavedToVault={async (createdId) => {
            await onStrategiesChanged();
            setSelectedId(createdId);
            setWorkspaceTab("vault");
            setNotice("Strategy cloned to Vault with version v1.");
          }}
        />
      ) : (
      <>

      {error && <div className="error-message" role="alert">{error}</div>}
      {notice && <div className="success-message" role="status">{notice}</div>}

      {showCreateForm && (
        <form className="strategy-form" onSubmit={createStrategy}>
          <h3>Create strategy</h3>

          <label htmlFor="strategy-name">Strategy name</label>
          <input
            id="strategy-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={100}
            required
            placeholder="Example: SMA crossover baseline"
            disabled={saving}
          />

          <label htmlFor="strategy-description">Description</label>
          <textarea
            id="strategy-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            maxLength={10000}
            rows={3}
            placeholder="Describe the research purpose and assumptions."
            disabled={saving}
          />

          <button className="login-button" type="submit" disabled={saving}>
            {saving ? "Creating..." : "Create strategy"}
          </button>
        </form>
      )}

      {strategyState === "loading" ? (
        <p className="panel-message">Loading strategy workspace...</p>
      ) : strategyState === "unavailable" ? (
        <p className="panel-message panel-error" role="status">
          {strategyError || "The strategy response was invalid."}
        </p>
      ) : strategies.length === 0 ? (
        <p className="panel-message">No strategies have been registered.</p>
      ) : (
        <div className="strategy-workspace-grid">
          <aside className="strategy-selector">
            <h3>Strategies <span>{strategies.length}</span></h3>

            {strategies.map((strategy) => (
              <button
                type="button"
                key={strategy.id}
                className={`strategy-selector-item ${selectedId === strategy.id ? "selected" : ""}`}
                onClick={() => {
                  setSelectedId(strategy.id);
                  setError("");
                  setNotice("");
                }}
              >
                <span>
                  <strong>{strategy.name}</strong>
                  <small>#{strategy.id}</small>
                </span>
                <span className={`strategy-status status-${strategy.status}`}>
                  {strategy.status}
                </span>
              </button>
            ))}
          </aside>

          <div className="strategy-workspace-detail">
            {selectedStrategy && (
              <>
                <div className="strategy-detail-heading">
                  <div>
                    <span className="eyebrow">SELECTED STRATEGY</span>
                    <h3>{selectedStrategy.name}</h3>
                    <p>{selectedStrategy.description || "No description provided."}</p>
                    <small>Created: {dateLabel(selectedStrategy.created_at)}</small>
                  </div>

                  <span className={`strategy-status status-${selectedStrategy.status}`}>
                    {selectedStrategy.status}
                  </span>
                </div>

                <div className="strategy-status-actions">
                  <span>Change status:</span>
                  {(["draft", "active", "paused", "archived"] as StrategyStatus[]).map((status) => (
                    <button
                      type="button"
                      key={status}
                      className="secondary-button"
                      disabled={saving || selectedStrategy.status === status}
                      onClick={() => void changeStatus(status)}
                    >
                      {status}
                    </button>
                  ))}
                </div>

                <div className="strategy-section-heading">
                  <div>
                    <h3>Configuration versions</h3>
                    <p>Each version stores an immutable configuration snapshot.</p>
                  </div>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={!canCreateVersion || saving}
                    onClick={() => setShowVersionForm((value) => !value)}
                  >
                    {showVersionForm ? "Cancel" : "New version"}
                  </button>
                </div>

                {showVersionForm && (
                  <form className="strategy-form version-form" onSubmit={createVersion}>
                    <h3>New moving-average version</h3>

                    <label htmlFor="strategy-instrument">Instrument</label>
                    <input
                      id="strategy-instrument"
                      value={instrument}
                      onChange={(event) => setInstrument(event.target.value)}
                      minLength={3}
                      maxLength={20}
                      pattern="[A-Za-z0-9_]+"
                      required
                      disabled={saving}
                    />

                    <label htmlFor="strategy-timeframe">Timeframe</label>
                    <select
                      id="strategy-timeframe"
                      value={timeframe}
                      onChange={(event) => setTimeframe(event.target.value)}
                      disabled={saving}
                    >
                      {TIMEFRAMES.map((item) => (
                        <option key={item} value={item}>{item}</option>
                      ))}
                    </select>

                    <div className="strategy-period-grid">
                      <div>
                        <label htmlFor="fast-period">Fast period</label>
                        <input
                          id="fast-period"
                          type="number"
                          min={1}
                          max={9999}
                          step={1}
                          value={fastPeriod}
                          onChange={(event) => setFastPeriod(event.target.value)}
                          required
                          disabled={saving}
                        />
                      </div>
                      <div>
                        <label htmlFor="slow-period">Slow period</label>
                        <input
                          id="slow-period"
                          type="number"
                          min={2}
                          max={10000}
                          step={1}
                          value={slowPeriod}
                          onChange={(event) => setSlowPeriod(event.target.value)}
                          required
                          disabled={saving}
                        />
                      </div>
                    </div>

                    <p className="panel-footnote">
                      Configuration: moving_average_crossover. Fast period must be smaller than slow period.
                    </p>

                    <button className="login-button" type="submit" disabled={saving}>
                      {saving ? "Saving..." : "Create version"}
                    </button>
                  </form>
                )}

                {detailsLoading ? (
                  <p className="panel-message">Loading versions...</p>
                ) : versions.length === 0 ? (
                  <p className="panel-message">No versions created for this strategy.</p>
                ) : (
                  <div className="strategy-version-list">
                    {versions.map((version) => (
                      <button
                        type="button"
                        key={version.id}
                        className={`strategy-version-item ${selectedVersion === version.version ? "selected" : ""}`}
                        onClick={() => setSelectedVersion(version.version)}
                      >
                        <span>
                          <strong>Version {version.version}</strong>
                          <small>
                            {version.instrument} · {version.timeframe} · {summarizeConfig(version.configuration)}
                          </small>
                        </span>
                        <small>{dateLabel(version.created_at)}</small>
                      </button>
                    ))}
                  </div>
                )}

                <div className="strategy-section-heading" id="research-evaluation">
                  <div>
                    <h3>Research evaluation</h3>
                    <p>
                      Evaluate the selected version against completed historical
                      candles. This stores a research signal only.
                    </p>
                  </div>
                </div>

                {selectedVersion === null ? (
                  <p className="panel-message">
                    Select a strategy version to inspect eligible candle feeds.
                  </p>
                ) : sourceLoading ? (
                  <p className="panel-message">Checking available candle feeds...</p>
                ) : sources.length === 0 ? (
                  <p className="panel-message">
                    No eligible candle sources are available for this version.
                    The feed must contain at least{" "}
                    {(() => {
                      const currentVersion = versions.find(
                        (item) => item.version === selectedVersion,
                      );
                      return currentVersion === undefined
                        ? "the required number of"
                        : requiredCandlesForConfig(currentVersion.configuration);
                    })()}{" "}
                    completed candles.
                  </p>
                ) : (
                  <div className="strategy-form">
                    <label htmlFor="evaluation-source">Candle source</label>
                    <select
                      id="evaluation-source"
                      value={selectedSource}
                      onChange={(event) => setSelectedSource(event.target.value)}
                      disabled={saving}
                    >
                      {sources.map((item) => (
                        <option key={item.source} value={item.source}>
                          {item.source} ({item.candle_count} candles)
                        </option>
                      ))}
                    </select>

                    <p className="panel-footnote">
                      Only completed candles matching this version's instrument
                      and timeframe are considered.
                    </p>

                    <button
                      type="button"
                      className="login-button"
                      onClick={() => void evaluateSelectedVersion()}
                      disabled={
                        saving ||
                        !selectedSource ||
                        selectedStrategy?.status !== "active"
                      }
                    >
                      {saving ? "Evaluating..." : "Evaluate selected version"}
                    </button>

                    {selectedStrategy?.status !== "active" && (
                      <p className="panel-footnote">
                        Activate this strategy before evaluating it.
                      </p>
                    )}
                  </div>
                )}

                <div className="strategy-section-heading signals-heading">
                  <div>
                    <h3 id="signal-history">Signal history</h3>
                    <p>Stored evaluation records. These are not executed trades.</p>
                  </div>
                </div>

                {signals.length === 0 ? (
                  <p className="panel-message">No signal records available.</p>
                ) : (
                  <div className="strategy-signals-table-wrap">
                    <table className="strategy-signals-table">
                      <thead>
                        <tr>
                          <th>Action</th>
                          <th>Fast SMA</th>
                          <th>Slow SMA</th>
                          <th>Candle ID</th>
                          <th>Evaluated</th>
                        </tr>
                      </thead>
                      <tbody>
                        {signals
                          .filter((signal) => {
                            if (selectedVersion === null) return true;
                            const version = versions.find((item) => item.version === selectedVersion);
                            return !version || signal.strategy_version_id === version.id;
                          })
                          .map((signal) => (
                            <tr key={signal.id}>
                              <td><strong className={`signal-${signal.action.toLowerCase()}`}>{signal.action}</strong></td>
                              <td>{signal.fast_sma}</td>
                              <td>{signal.slow_sma}</td>
                              <td>{signal.candle_id}</td>
                              <td>{dateLabel(signal.evaluated_at)}</td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
      </>
      )}

      <p className="strategy-workspace-disclaimer">
        Demo &amp; research workspace only.
      </p>
    </section>
  );
}



