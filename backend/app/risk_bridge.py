"""Synchronous bridge from backend history queries to the risk engine."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from risk_engine.scoring import (
    RiskFactor,
    RiskResult,
    assess_data_availability,
    compute_risk,
)

from app.db import (
    get_data_as_of,
    get_latest_risk_result,
    get_person_history,
    store_risk_result,
)


@dataclass(frozen=True)
class RefreshOutcome:
    """Result of refreshing one person's risk state without leaking to UI."""

    result_id: str | None
    result: RiskResult | None
    data_available: bool
    unavailable_reason: str | None = None
    latest_source_date: str | None = None
    last_known: dict[str, Any] | None = None


def refresh_person_risk(
    person_id: str,
    *,
    force: bool = False,
) -> RefreshOutcome:
    """Reuse the latest stored result for read-only refresh or recompute once.

    Stale, missing, or untrustworthy source data fails closed: no new result is
    persisted, and the last-known state is returned with its timestamp so
    authorized operators can see the limitation.
    """

    reference_date = get_data_as_of()
    latest = get_latest_risk_result(person_id)
    last_known = _last_known_from_row(latest)

    try:
        history = get_person_history(person_id)
    except Exception:
        return RefreshOutcome(
            result_id=None,
            result=None,
            data_available=False,
            unavailable_reason="computation_unavailable",
            last_known=last_known,
        )

    reason, latest_source_date = assess_data_availability(
        history,
        evaluated_on=reference_date,
    )
    if reason is not None:
        return RefreshOutcome(
            result_id=None,
            result=None,
            data_available=False,
            unavailable_reason=reason,
            latest_source_date=(
                latest_source_date.isoformat() if latest_source_date else None
            ),
            last_known=last_known,
        )

    if not force and latest is not None:
        return RefreshOutcome(
            result_id=latest["id"],
            result=_risk_result_from_row(latest),
            data_available=True,
            latest_source_date=(
                latest_source_date.isoformat() if latest_source_date else None
            ),
        )

    try:
        result = compute_risk(history, evaluated_on=reference_date)
    except Exception:
        return RefreshOutcome(
            result_id=None,
            result=None,
            data_available=False,
            unavailable_reason="computation_unavailable",
            latest_source_date=(
                latest_source_date.isoformat() if latest_source_date else None
            ),
            last_known=last_known,
        )

    if result.status == "data_unavailable":
        return RefreshOutcome(
            result_id=None,
            result=None,
            data_available=False,
            unavailable_reason="computation_unavailable",
            latest_source_date=(
                latest_source_date.isoformat() if latest_source_date else None
            ),
            last_known=last_known,
        )

    result_id = store_risk_result(person_id, result)
    return RefreshOutcome(
        result_id=result_id,
        result=result,
        data_available=True,
        latest_source_date=(
            latest_source_date.isoformat() if latest_source_date else None
        ),
    )


def recompute_person_risk(
    person_id: str,
    *,
    force: bool = True,
) -> tuple[str | None, RiskResult]:
    """Compute and persist a result, reusing it for read-only refreshes."""

    outcome = refresh_person_risk(person_id, force=force)
    if outcome.result is not None:
        return outcome.result_id, outcome.result
    return None, RiskResult(
        status="data_unavailable",
        score=None,
        display_score=None,
        flagged=False,
        factors=[],
        suggested_tier=None,
    )


def _last_known_from_row(row: Any) -> dict[str, Any] | None:
    """Convert a stored risk-result row into a limitation summary."""

    if row is None:
        return None
    return {
        "last_known_at": row["computed_at"],
        "last_known_status": row["status"],
        "last_known_flagged": bool(row["flagged"]),
        "last_known_score": (
            float(row["score"]) if row["score"] is not None else None
        ),
    }


def _risk_result_from_row(row: object) -> RiskResult:
    """Convert a stored SQLite result back to the engine result type."""

    factors = json.loads(row["factors"] or "[]")
    return RiskResult(
        status=row["status"],
        score=float(row["score"]) if row["score"] is not None else None,
        display_score=(
            min(100, round(float(row["score"]) * 25))
            if row["score"] is not None
            else None
        ),
        flagged=bool(row["flagged"]),
        factors=[RiskFactor(**factor) for factor in factors],
        suggested_tier=row["suggested_tier"],
    )
