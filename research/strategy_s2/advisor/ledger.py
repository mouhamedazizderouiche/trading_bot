"""Append-only recommendation ledger with mandatory expiry enforcement (Amendment A9)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from research.strategy_s2.types import RecommendationRecord


def append_recommendation(ledger_path: Path, rec: RecommendationRecord) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "recommendation_id": rec.recommendation_id,
        "timestamp_utc": rec.timestamp_utc.astimezone(timezone.utc).isoformat(),
        "expires_at_utc": rec.expires_at_utc.astimezone(timezone.utc).isoformat(),
        "source": rec.source,
        "model": rec.model,
        "model_version": rec.model_version,
        "inputs_sha256": rec.inputs_sha256,
        "output": {
            "strategy_id": rec.output.strategy_id,
            "rationale": rec.output.rationale,
            "confidence": str(rec.output.confidence),
            "evidence_refs": list(rec.output.evidence_refs),
            "risk_flags": list(rec.output.risk_flags),
        },
        "user_decision": rec.user_decision,
        "decision_actor": rec.decision_actor,
        "decision_timestamp_utc": (
            rec.decision_timestamp_utc.astimezone(timezone.utc).isoformat()
            if rec.decision_timestamp_utc
            else None
        ),
    }
    with ledger_path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")


def record_user_decision(
    rec: RecommendationRecord,
    decision: Literal["ACCEPTED", "REJECTED"],
    actor: str,
    now_utc: datetime | None = None,
) -> RecommendationRecord:
    """Enforce Baseline Decision 9 & Amendment A9: expired recommendations cannot be accepted."""
    now = now_utc or datetime.now(timezone.utc)
    if decision == "ACCEPTED" and now > rec.expires_at_utc:
        return RecommendationRecord(
            recommendation_id=rec.recommendation_id,
            timestamp_utc=rec.timestamp_utc,
            expires_at_utc=rec.expires_at_utc,
            source=rec.source,
            model=rec.model,
            model_version=rec.model_version,
            inputs_sha256=rec.inputs_sha256,
            output=rec.output,
            user_decision="EXPIRED",
            decision_actor=actor,
            decision_timestamp_utc=now,
        )
    return RecommendationRecord(
        recommendation_id=rec.recommendation_id,
        timestamp_utc=rec.timestamp_utc,
        expires_at_utc=rec.expires_at_utc,
        source=rec.source,
        model=rec.model,
        model_version=rec.model_version,
        inputs_sha256=rec.inputs_sha256,
        output=rec.output,
        user_decision=decision,
        decision_actor=actor,
        decision_timestamp_utc=now,
    )
