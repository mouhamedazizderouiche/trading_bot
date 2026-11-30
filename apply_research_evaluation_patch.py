from pathlib import Path
from datetime import datetime
import shutil

root = Path(".")
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

def patch(path, replacements):
    path = root / path
    original = path.read_text(encoding="utf-8")
    updated = original

    for old, new in replacements:
        count = updated.count(old)
        if count != 1:
            raise RuntimeError(
                f"{path}: expected one occurrence, found {count}:\n{old[:180]}"
            )
        updated = updated.replace(old, new, 1)

    backup = path.with_name(path.name + f".backup_{stamp}")
    shutil.copy2(path, backup)
    path.write_text(updated, encoding="utf-8")
    print(f"PATCHED {path} (backup: {backup.name})")


# ---------------------------------------------------------
# Backend: source discovery repository query
# ---------------------------------------------------------
patch(
    "backend/app/domains/market_data/repositories/candle_repository.py",
    [
        (
            "from sqlalchemy import select",
            "from sqlalchemy import func, select",
        ),
        (
            "\n\nasync def list_candles(\n",
            '''

async def list_candle_sources(
    session: AsyncSession,
    *,
    instrument: str,
    timeframe: str,
    min_candles: int = 1,
) -> list[dict]:
    """List candle feeds with enough completed records for research evaluation."""

    if type(min_candles) is not int or not 1 <= min_candles <= 10001:
        raise ValueError("min_candles must be between 1 and 10001")

    statement = (
        select(
            MarketCandleRecord.source,
            func.count(MarketCandleRecord.id).label("candle_count"),
            func.max(MarketCandleRecord.timestamp).label("latest_candle_at"),
        )
        .where(
            MarketCandleRecord.instrument == instrument,
            MarketCandleRecord.timeframe == timeframe,
            MarketCandleRecord.is_complete.is_(True),
        )
        .group_by(MarketCandleRecord.source)
        .having(func.count(MarketCandleRecord.id) >= min_candles)
        .order_by(MarketCandleRecord.source.asc())
    )

    result = await session.execute(statement)

    return [
        {
            "source": source,
            "candle_count": int(candle_count),
            "latest_candle_at": latest_candle_at,
        }
        for source, candle_count, latest_candle_at in result.all()
    ]


async def list_candles(
''',
        ),
    ],
)


# ---------------------------------------------------------
# Backend: API endpoint
# ---------------------------------------------------------
patch(
    "backend/app/api/routes/market_data.py",
    [
        (
            "from app.domains.market_data.repositories.candle_repository import (\n"
            "    list_candles,\n"
            "    list_latest_candles,\n"
            ")",
            "from app.domains.market_data.repositories.candle_repository import (\n"
            "    list_candles,\n"
            "    list_candle_sources,\n"
            "    list_latest_candles,\n"
            ")",
        ),
        (
            '\n\n@router.get("/candles", response_model=list[MarketCandleRead])\n',
            '''

@router.get("/sources")
async def get_candle_sources(
    instrument: Annotated[
        str,
        Query(min_length=3, max_length=20, pattern=r"^[A-Z0-9_]+$"),
    ],
    timeframe: Timeframe,
    min_candles: int = Query(default=1, ge=1, le=10001),
    session: AsyncSession = Depends(get_db),
):
    """Return available completed-candle feeds for a research configuration."""

    return await list_candle_sources(
        session,
        instrument=instrument,
        timeframe=timeframe,
        min_candles=min_candles,
    )


@router.get("/candles", response_model=list[MarketCandleRead])
''',
        ),
    ],
)


# ---------------------------------------------------------
# Backend: source endpoint regression test
# ---------------------------------------------------------
patch(
    "backend/app/domains/market_data/tests/test_market_data_api.py",
    [
        (
            "    def params(self, **overrides):\n",
            '''    async def test_source_discovery_filters_by_minimum_candle_count(self):
        await self.insert_candles(3)

        response = await self.client.get(
            "/api/v1/market-data/sources",
            params={
                "instrument": "XAUUSD",
                "timeframe": "1m",
                "min_candles": 3,
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["source"], self.source)
        self.assertEqual(data[0]["candle_count"], 3)
        self.assertIsNotNone(data[0]["latest_candle_at"])

        insufficient = await self.client.get(
            "/api/v1/market-data/sources",
            params={
                "instrument": "XAUUSD",
                "timeframe": "1m",
                "min_candles": 4,
            },
        )

        self.assertEqual(insufficient.status_code, 200)
        self.assertEqual(insufficient.json(), [])

    def params(self, **overrides):
''',
        ),
    ],
)


# ---------------------------------------------------------
# Frontend: source type and state
# ---------------------------------------------------------
patch(
    "frontend/src/StrategyWorkspace.tsx",
    [
        (
            "type Props = {\n",
            '''type CandleSource = {
  source: string;
  candle_count: number;
  latest_candle_at: string | null;
};

type Props = {
''',
        ),
        (
            "  const [signals, setSignals] = useState<StrategySignal[]>([]);\n",
            """  const [signals, setSignals] = useState<StrategySignal[]>([]);
  const [sources, setSources] = useState<CandleSource[]>([]);
  const [selectedSource, setSelectedSource] = useState("");
  const [sourceLoading, setSourceLoading] = useState(false);
""",
        ),
        (
            "  useEffect(() => {\n    const selectedExists =\n",
            '''  const loadCandleSources = useCallback(async (version: StrategyVersion) => {
    setSourceLoading(true);
    setSources([]);
    setSelectedSource("");

    try {
      const requiredCandles = version.configuration.slow_period + 1;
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
''',
        ),
        (
            "  async function refreshWorkspace() {\n",
            '''  async function evaluateSelectedVersion() {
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
''',
        ),
        (
            '                <div className="strategy-section-heading signals-heading">\n',
            '''                <div className="strategy-section-heading">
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
                    {versions.find((item) => item.version === selectedVersion)
                      ?.configuration.slow_period + 1 || "the required number of"}{" "}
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
''',
        ),
    ],
)

print()
print("All implementation patches applied.")
