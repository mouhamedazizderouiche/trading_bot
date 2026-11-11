from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class StrategyVersion(Base):
    __tablename__ = "strategy_versions"

    __table_args__ = (
        UniqueConstraint(
            "strategy_id",
            "version",
            name="uq_strategy_versions_strategy_version",
        ),
        CheckConstraint(
            "version > 0",
            name="ck_strategy_versions_version_positive",
        ),
        CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_strategy_versions_instrument_format",
        ),
        CheckConstraint(
            "length(timeframe) BETWEEN 1 AND 20 "
            "AND timeframe = btrim(timeframe)",
            name="ck_strategy_versions_timeframe",
        ),
        CheckConstraint(
            "jsonb_typeof(configuration) = 'object'",
            name="ck_strategy_versions_configuration_object",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    strategy_id: Mapped[int] = mapped_column(
        ForeignKey(
            "strategies.id",
            name="fk_strategy_versions_strategy_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    instrument: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    timeframe: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    configuration: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )