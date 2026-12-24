# API Contracts — Finalize Now, Build in Parallel From Here

All Backend endpoints require `Authorization: Bearer <JWT>` except `/login`. JWT payload includes `person_id` and `role` (`personnel` | `welfare_officer` | `commander`).

---

## 1. `POST /login`

**Request**
```json
{
  "service_id": "CRPF-DEMO-00123",
  "password": "demo-password"
}
```

**Response `200`**
```json
{
  "access_token": "eyJhbGciOi...",
  "role": "personnel",
  "person_id": "p_00123"
}
```

---

## 2. `POST /checkins` — Mobile App → Backend

**Request** (role: `personnel`, can only submit for own `person_id`, taken from JWT — not in body)
```json
{
  "mood_score": 3,
  "note": "Rough week, extra duty hours",
  "structured_responses": {
    "sleep_quality": 2,
    "irritability": 3,
    "energy_level": 2
  }
}
```

**Response `200`** — **intentionally minimal, never a score, notes, or welfare state (Decision 2)**
```json
{
  "status": "received",
  "checkin_id": "c_88213",
  "timestamp": "2026-08-23T14:02:00Z"
}
```

Optional free-text `note` values are stored separately from risk factors. They are
only available to an authorized Welfare Officer through the explicit audited
`GET /alerts/{alert_id}/notes` detail workflow.

---

## 3. Backend → Risk Engine — **In-Process Function Call, Not HTTP** (Decision 3)

This is not a network contract — `/backend` imports `/risk-engine` directly. The function signature below **is** the contract; both teams build against this shape.

```python
# risk_engine/scoring.py

def compute_risk(
    history: PersonHistory,
    *,
    evaluated_on: date | str | None = None,
) -> RiskResult:
    """
    history: aggregated leave/duty/checkin/(optional biometric) records
             for one person, with enough metadata to determine
             days-of-history and duty-cycle count.
    evaluated_on: optional reference date used for freshness checks and
                  anchoring the 21-day evaluation window.
    """
```

**`PersonHistory` (input shape, as a dataclass/dict)**
```json
{
  "person_id": "p_00123",
  "days_of_history": 42,
  "duty_cycles_recorded": 6,
  "leave_records": [{"date": "2026-07-01", "type": "annual"}],
  "duty_records": [{"date": "2026-08-20", "hours": 14}],
  "checkins": [{"date": "2026-08-22", "mood_score": 3}],
  "biometric_consent": false,
  "biometric_records": []
}
```

**`RiskResult` (output shape)**

Cold-start case (Decision 1 — fewer than 14 history days or fewer than 3 duty cycles):
```json
{
  "status": "baseline_building",
  "score": null,
  "display_score": null,
  "flagged": false,
  "factors": []
}
```

Scored case (strict threshold: **only `score > 2.0` flags**; `suggested_tier` is present only for flagged results):
```json
{
  "status": "scored",
  "score": 2.4,
  "display_score": 60,
  "flagged": true,
  "factors": [
    {"factor": "leave_frequency", "deviation": "-60% vs personal baseline"},
    {"factor": "duty_hours", "deviation": "+40% vs personal baseline"},
    {"factor": "checkin_gap_days", "deviation": "21 days since last voluntary check-in"}
  ],
  "suggested_tier": "informal_checkin"
}
```

Fail-closed case (source data older than 7 days relative to the reference date, or
no dated source records when history floors are otherwise present):
```json
{
  "status": "data_unavailable",
  "score": null,
  "display_score": null,
  "flagged": false,
  "factors": []
}
```
A `data_unavailable` result is never persisted and never creates an alert; the
backend preserves the person's last-known stored result and timestamp and
reports the limitation to authorized operators.

---

## 4. `GET /alerts` — Backend → Dashboard (Welfare Officer view only)

**Response `200`** (role: `welfare_officer` required — enforced server-side; only personnel in the officer's own unit are included)
```json
{
  "alerts": [
    {
      "alert_id": "r_88213",
      "person_id": "p_00123",
      "flagged_at": "2026-08-23T09:00:00Z",
      "score": 2.4,
      "display_score": 60,
      "factors": [
        {"factor": "leave_frequency", "deviation": "-60% vs personal baseline"},
        {"factor": "duty_hours", "deviation": "+40% vs personal baseline"}
      ],
      "suggested_tier": "informal_checkin",
      "status": "open",
      "follow_up_date": null,
      "status_updated_at": null,
      "has_checkin_notes": true
    }
  ],
  "data_as_of": "2026-08-24",
  "data_limitations": [
    {
      "person_id": "p_00124",
      "reason": "stale_source_data",
      "latest_source_date": "2026-08-01",
      "last_known_at": "2026-08-02T09:00:00Z",
      "last_known_status": "scored",
      "last_known_flagged": false,
      "last_known_score": 1.42
    }
  ]
}
```

`display_score` is an integer from 0 to 100 computed as `min(100, round(score * 25))`; the flag threshold `score = 2.0` maps to `display_score = 50`. The raw `score` remains the deviation score and never appears in Personnel or Commander responses.

**Queue semantics**

- The active queue shows only the newest flagged result per monitored person.
- A read-only refresh reuses each person's latest stored result and does not create duplicate computations.
- Logging a `closed` intervention removes the alert from the active queue while retaining its result and intervention history. A newer flagged result for the same person appears as a new active alert even if an older alert was closed. Logging `reviewed` or `follow_up_scheduled` on a closed alert reopens it because workflow state is the latest intervention.
- `status` is `open` before any intervention, or the latest intervention status (`reviewed`, `follow_up_scheduled`, `closed`).
- `has_checkin_notes` is a boolean only; note text is never included in alert listing or detail responses.
- Each alert shown in the authorized queue creates an access-log accountability record.

**`GET /alerts/{alert_id}`** — welfare officer detail for one flagged alert in the same unit. Returns the same `AlertItem` shape (including closed alerts, for history) and records a detail access in `access_logs`. Cross-unit access returns `403`; unknown alert returns `404`.

**`GET /alerts/{alert_id}/notes`** — explicit, audited note-detail workflow. Welfare officer only, same-unit only.
```json
{
  "alert_id": "r_88213",
  "notes": [
    {
      "checkin_id": "checkin_p_00013_01",
      "timestamp": "2026-06-02T12:45:00Z",
      "note": "Taking time to recharge"
    }
  ]
}
```
Every returned note creates its own `access_logs` accountability record. Personnel and Commander roles return `403`; cross-unit access returns `403`.

**`POST /alerts/{alert_id}/log`** — welfare officer logs an outcome
```json
{
  "action_taken": "informal_checkin_completed",
  "notes": "Spoke with individual, referred to counseling voluntarily",
  "status": "follow_up_scheduled",
  "follow_up_date": "2026-08-30"
}
```

`status` is one of `reviewed`, `follow_up_scheduled`, or `closed`. The
`follow_up_date` is optional and is used only when a human follow-up is
scheduled. The response is:
```json
{
  "status": "logged",
  "alert_id": "r_88213"
}
```
The individual-level intervention log creates an access-log accountability
record in addition to the intervention history.

---

## 5. `GET /unit-summary` — Backend → Dashboard (Commander view only)

**Response `200`** (role: `commander` required — **no `person_id`, names, notes, scores, or individual alerts exist in this response, by design**)
```json
{
  "unit": "3rd Company",
  "trend_30d": [
    {"date": "2026-07-24", "avg_risk_indicator": 0.8, "checkin_participation_rate": 78.0},
    {"date": "2026-08-23", "avg_risk_indicator": 1.6, "checkin_participation_rate": 84.0}
  ],
  "open_alert_count": 4,
  "personnel_count": 87,
  "data_as_of": "2026-08-24",
  "data_limited": false,
  "limited_personnel_count": 0
}
```

`checkin_participation_rate` is the percentage of the unit that checked in on that day, from 0 to 100, alongside `avg_risk_indicator` (an aggregate deviation indicator). `data_limited` and `limited_personnel_count` communicate source-data freshness only as aggregate counts; no individual identifiers are exposed. Commander-facing UI copy uses "unit welfare trend" or "aggregate deviation indicator" rather than individual risk language.
