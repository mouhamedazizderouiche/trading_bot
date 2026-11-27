import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.models import Strategy, StrategyVersion
from app.domains.strategy.services.configuration import (
    StrategyConfigurationError,
    validate_strategy_configuration,
)
from app.domains.strategy.repositories import (
    create_strategy as repository_create_strategy,
    create_strategy_version as repository_create_strategy_version,
    get_next_version_number,
    get_strategy as repository_get_strategy,
    get_strategy_for_update,
    get_strategy_version as repository_get_strategy_version,
    list_strategies as repository_list_strategies,
    list_strategy_versions as repository_list_strategy_versions,
)


MAX_STRATEGY_ID = 2_147_483_647
VALID_STATUSES = {"draft", "active", "paused", "archived"}

TIMEFRAME_ALIASES = {
    "M1": "1m",
    "M5": "5m",
    "M15": "15m",
    "M30": "30m",
    "H1": "1h",
    "H4": "4h",
    "D1": "1d",
}
SUPPORTED_TIMEFRAMES = frozenset({
    "1m", "5m", "15m", "30m", "1h", "4h", "1d",
})


class StrategyValidationError(ValueError):
    """Raised when strategy input violates business rules."""


class StrategyNotFoundError(LookupError):
    """Raised when a strategy or strategy version does not exist."""


def _validate_strategy_id(strategy_id: int) -> None:
    if (
        not isinstance(strategy_id, int)
        or isinstance(strategy_id, bool)
        or strategy_id <= 0
        or strategy_id > MAX_STRATEGY_ID
    ):
        raise StrategyValidationError("strategy_id must be a valid positive integer")


def _normalize_name(name: str) -> str:
    if not isinstance(name, str):
        raise StrategyValidationError("Strategy name must be a string")

    normalized = name.strip()
    if not normalized:
        raise StrategyValidationError("Strategy name cannot be empty")
    if len(normalized) > 100:
        raise StrategyValidationError("Strategy name cannot exceed 100 characters")

    return normalized


def _normalize_description(description: str | None) -> str | None:
    if description is None:
        return None
    if not isinstance(description, str):
        raise StrategyValidationError("Description must be a string or None")

    normalized = description.strip()
    return normalized or None


def _normalize_status(status: str) -> str:
    if not isinstance(status, str):
        raise StrategyValidationError("Strategy status must be a string")

    normalized = status.strip().lower()
    if normalized not in VALID_STATUSES:
        raise StrategyValidationError(
            "Status must be draft, active, paused, or archived"
        )

    return normalized


def _normalize_instrument(instrument: str) -> str:
    if not isinstance(instrument, str):
        raise StrategyValidationError("Instrument must be a string")

    normalized = instrument.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]{3,20}", normalized, flags=re.ASCII):
        raise StrategyValidationError("Instrument format is invalid")

    return normalized


def _normalize_timeframe(timeframe: str) -> str:
    if not isinstance(timeframe, str):
        raise StrategyValidationError("Timeframe must be a string")

    value = timeframe.strip()

    if not value or len(value) > 20:
        raise StrategyValidationError("Timeframe is invalid")

    normalized = TIMEFRAME_ALIASES.get(value.upper(), value.lower())

    if normalized not in SUPPORTED_TIMEFRAMES:
        raise StrategyValidationError("Unsupported candle timeframe")

    return normalized


def _validate_configuration(
    configuration: dict[str, Any],
) -> dict[str, Any]:
    try:
        return validate_strategy_configuration(configuration)
    except StrategyConfigurationError as exc:
        raise StrategyValidationError(str(exc)) from exc


async def create_strategy(
    session: AsyncSession,
    *,
    name: str,
    description: str | None = None,
) -> Strategy:
    return await repository_create_strategy(
        session,
        name=_normalize_name(name),
        description=_normalize_description(description),
    )


async def get_strategy(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> Strategy:
    _validate_strategy_id(strategy_id)

    strategy = await repository_get_strategy(
        session,
        strategy_id=strategy_id,
    )
    if strategy is None:
        raise StrategyNotFoundError(
            f"Strategy {strategy_id} does not exist"
        )

    return strategy


async def list_strategies(
    session: AsyncSession,
) -> list[Strategy]:
    return await repository_list_strategies(session)


async def update_strategy_status(
    session: AsyncSession,
    *,
    strategy_id: int,
    status: str,
) -> Strategy:
    _validate_strategy_id(strategy_id)
    normalized_status = _normalize_status(status)

    strategy = await get_strategy_for_update(
        session,
        strategy_id=strategy_id,
    )
    if strategy is None:
        raise StrategyNotFoundError(
            f"Strategy {strategy_id} does not exist"
        )

    strategy.status = normalized_status
    await session.flush()

    # Resolve SQL-expression-generated timestamps before response serialization.
    await session.refresh(strategy)

    return strategy


async def create_strategy_version(
    session: AsyncSession,
    *,
    strategy_id: int,
    instrument: str,
    timeframe: str,
    configuration: dict[str, Any],
) -> StrategyVersion:
    _validate_strategy_id(strategy_id)

    normalized_instrument = _normalize_instrument(instrument)
    normalized_timeframe = _normalize_timeframe(timeframe)
    validated_configuration = _validate_configuration(configuration)

    # Serialize version allocation for this strategy.
    # The parent-row lock prevents concurrent requests from choosing
    # the same next version number.
    strategy = await get_strategy_for_update(
        session,
        strategy_id=strategy_id,
    )
    if strategy is None:
        raise StrategyNotFoundError(
            f"Strategy {strategy_id} does not exist"
        )

    if strategy.status == "archived":
        raise StrategyValidationError(
            "Cannot create a version for an archived strategy"
        )

    next_version = await get_next_version_number(
        session,
        strategy_id=strategy_id,
    )

    return await repository_create_strategy_version(
        session,
        strategy_id=strategy_id,
        version=next_version,
        instrument=normalized_instrument,
        timeframe=normalized_timeframe,
        configuration=validated_configuration,
    )


async def get_strategy_version(
    session: AsyncSession,
    *,
    strategy_id: int,
    version: int,
) -> StrategyVersion:
    _validate_strategy_id(strategy_id)

    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version <= 0
    ):
        raise StrategyValidationError("version must be a positive integer")

    strategy_version = await repository_get_strategy_version(
        session,
        strategy_id=strategy_id,
        version=version,
    )
    if strategy_version is None:
        raise StrategyNotFoundError(
            f"Strategy version {strategy_id}:{version} does not exist"
        )

    return strategy_version


async def list_strategy_versions(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> list[StrategyVersion]:
    await get_strategy(session, strategy_id=strategy_id)
    return await repository_list_strategy_versions(
        session,
        strategy_id=strategy_id,
    )
