"""Welfare Officer alert, note-detail, and intervention route definitions."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import require_roles
from app.db import (
    get_alert,
    get_checkin_notes,
    get_data_as_of,
    get_latest_intervention,
    get_person_identity,
    get_personnel_ids,
    has_checkin_notes,
    list_open_alerts,
    log_intervention,
    record_access,
)
from app.risk_bridge import refresh_person_risk
from app.schemas import (
    AlertFactor,
    AlertItem,
    AlertNote,
    AlertNotesResponse,
    AlertsResponse,
    AuthenticatedUser,
    DataLimitation,
    InterventionLogRequest,
    InterventionLogResponse,
)


router = APIRouter()


def _authorized_alert(alert_id: str, user: AuthenticatedUser) -> Any:
    """Resolve one flagged alert within the officer's authorized unit."""

    alert = get_alert(alert_id)
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alert not found",
        )
    target = get_person_identity(alert["person_id"])
    if target is None or target["unit"] != user.unit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access restricted to own unit",
        )
    return alert


def _alert_item(
    alert: Any,
    *,
    alert_status: str,
    follow_up_date: str | None,
    status_updated_at: str | None,
) -> AlertItem:
    """Shape an alert without incidental check-in note content."""

    factors = json.loads(alert["factors"] or "[]")
    score = float(alert["score"] or 0.0)
    return AlertItem(
        alert_id=alert["id"],
        person_id=alert["person_id"],
        flagged_at=alert["computed_at"],
        score=score,
        display_score=min(100, round(score * 25)),
        factors=[AlertFactor(**factor) for factor in factors],
        suggested_tier=alert["suggested_tier"],
        status=alert_status,
        follow_up_date=follow_up_date,
        status_updated_at=status_updated_at,
        has_checkin_notes=has_checkin_notes(alert["person_id"]),
    )


@router.get("/alerts", response_model=AlertsResponse)
def get_alerts(
    user: AuthenticatedUser = Depends(require_roles("welfare_officer")),
) -> AlertsResponse:
    """Refresh authorized unit risk and return explainable flagged cases."""

    data_as_of = get_data_as_of().isoformat()
    limitations: list[DataLimitation] = []
    for person_id in get_personnel_ids(user.unit):
        outcome = refresh_person_risk(person_id, force=False)
        if outcome.data_available:
            continue
        last_known = outcome.last_known or {}
        limitations.append(
            DataLimitation(
                person_id=person_id,
                reason=outcome.unavailable_reason or "computation_unavailable",
                latest_source_date=outcome.latest_source_date,
                last_known_at=last_known.get("last_known_at"),
                last_known_status=last_known.get("last_known_status"),
                last_known_flagged=last_known.get("last_known_flagged"),
                last_known_score=last_known.get("last_known_score"),
            )
        )

    rows = list_open_alerts(user.unit)
    alerts: list[AlertItem] = []
    for row in rows:
        record_access(user.person_id, row["person_id"], "viewed welfare alert queue")
        alerts.append(
            _alert_item(
                row,
                alert_status=row["alert_status"],
                follow_up_date=row["follow_up_date"],
                status_updated_at=row["status_updated_at"],
            )
        )
    return AlertsResponse(
        alerts=alerts,
        data_as_of=data_as_of,
        data_limitations=limitations,
    )


@router.get("/alerts/{alert_id}", response_model=AlertItem)
def get_alert_detail(
    alert_id: str,
    user: AuthenticatedUser = Depends(require_roles("welfare_officer")),
) -> AlertItem:
    """Return one unit-scoped alert and record the detail access."""

    alert = _authorized_alert(alert_id, user)
    record_access(user.person_id, alert["person_id"], "viewed welfare alert detail")
    latest_intervention = get_latest_intervention(alert_id)
    alert_status = latest_intervention["status"] if latest_intervention else "open"
    follow_up_date = (
        latest_intervention["follow_up_date"] if latest_intervention else None
    )
    status_updated_at = (
        latest_intervention["timestamp"] if latest_intervention else None
    )
    return _alert_item(
        alert,
        alert_status=alert_status,
        follow_up_date=follow_up_date,
        status_updated_at=status_updated_at,
    )


@router.get("/alerts/{alert_id}/notes", response_model=AlertNotesResponse)
def get_alert_notes(
    alert_id: str,
    user: AuthenticatedUser = Depends(require_roles("welfare_officer")),
) -> AlertNotesResponse:
    """Expose optional check-in notes only through an audited explicit action."""

    alert = _authorized_alert(alert_id, user)
    notes = get_checkin_notes(alert["person_id"])
    for note in notes:
        record_access(
            user.person_id,
            alert["person_id"],
            f"viewed check-in note {note['checkin_id']}",
        )
    return AlertNotesResponse(
        alert_id=alert_id,
        notes=[
            AlertNote(
                checkin_id=note["checkin_id"],
                timestamp=note["timestamp"],
                note=note["note"],
            )
            for note in notes
        ],
    )


@router.post(
    "/alerts/{alert_id}/log",
    response_model=InterventionLogResponse,
)
def log_alert_intervention(
    alert_id: str,
    request: InterventionLogRequest,
    user: AuthenticatedUser = Depends(require_roles("welfare_officer")),
) -> InterventionLogResponse:
    """Record an intervention only for an alert in the officer's unit."""

    alert = _authorized_alert(alert_id, user)
    log_intervention(
        alert_id,
        user.person_id,
        request.action_taken,
        request.notes,
        request.status,
        request.follow_up_date,
    )
    return InterventionLogResponse(status="logged", alert_id=alert_id)
