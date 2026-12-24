# Architecture — PS 26186

## Components

```
[Dashboard (single responsive React app,
role-conditional rendering for all three roles)]
                 | HTTPS/JSON
                 v
   [Backend — FastAPI] <--- in-process ---[Risk Engine — Python lib]
      |
      v
   [Postgres/SQLite]
```

- **Dashboard** is one responsive web app serving Commander, Welfare Officer, and Personnel views through role-conditional rendering. The Personnel view includes self-check-in and works on a phone-sized screen to satisfy the PS's mobile-based requirement.
- **Backend** is the single gatekeeper: every read or write to the database, and every call into the risk engine, goes through it. This is also where RBAC and consent checks are enforced — never in the frontend.
- **Risk Engine** is a Python library imported directly into the Backend process (Decision 3). It exposes one function boundary: `compute_risk(person_history) -> RiskResult`. No network hop, no separate deployment.
- **Dashboard** reads the `role` claim out of the JWT issued at login and conditionally renders the Commander view (aggregates only), Welfare Officer view (flagged individuals + reasons), or Personnel view (self-check-in). Same components, same bundle, different data and actions the API is willing to return for that role.

## Data Flow: Personnel Check-In → Alert

1. **Personnel submits a check-in** (mood scale, optional note, optional structured questions) via the responsive dashboard's Personnel view → `POST /checkins` on the Backend, authenticated as that person.
2. **Backend writes the check-in** to the database, tagged with `person_id` and `timestamp`. It returns `{"status": "received"}` to the Personnel view — **no score, ever, in this response** (Decision 2).
3. **Risk is recomputed at two fixed trigger points only — no async/background job:**
   - **Immediately, synchronously, right after a check-in is saved** in step 2 — the Backend pulls that person's full recent history (leave, duty hours, deployment record, check-ins, and — only if `biometric_consent = true` — biometric data) and calls `risk_engine.compute_risk(history)` in-process before the request completes.
   - **On `GET /alerts` as a read-only refresh** — the Backend computes and persists a result only when a monitored person has no stored result yet; otherwise it reuses the latest stored result without creating duplicate computations or alerts. Stale source data (older than 7 days relative to the snapshot reference date), missing dated records, or computation failures fail closed: no new result or alert is stored, and authorized operators see a data-limitation notice with any last-known state and timestamp.

   Both trigger points call the same in-process function; there is no separate scheduler, queue, or polling loop to build.
4. **Risk Engine checks history length first.** If `< 14 days` or `< 3 duty-cycle data points` → returns `{"status": "baseline_building"}` and stops (Decision 1). No score is computed or stored for this person yet.
5. **If enough history exists**, the Risk Engine computes a composite deviation z-score against that person's own historical baseline. Only a strict `score > 2.0` (Decision 4) flags a result; it includes the score, required contributing factors (e.g. "leave frequency -60% vs. baseline"), and a suggested response tier. Non-flagged results have no suggested tier.
6. **Backend stores the RiskResult** and, if flagged, makes it visible as an alert. Alert results are immutable. Intervention outcomes (`reviewed`, `follow_up_scheduled`, `closed`) carry the current human workflow state; the active queue shows each monitored person's newest flagged result while it is not closed, so a newer flagged result can reappear after an older one is closed. Optional check-in notes remain separate from scoring and are available only through the explicit, audited Welfare Officer note-detail endpoint.
7. **Welfare Officer's dashboard view** (`GET /alerts`, role = welfare_officer, own unit only, audited access) shows the queue with per-person reasons and follow-up state. **Commander's dashboard view** (`GET /unit-summary`, role = commander) only ever sees aggregated, non-identifying unit welfare trend and count data — enforced at the query and response level, not just the UI level. Personnel check-in responses contain only receipt fields.

## Where RBAC and Consent Gate Each Step

| Step | Gate |
|---|---|
| Personnel self-check-in submission | Person can only write their own check-in (JWT `person_id` must match) |
| Personnel self-check-in response | Hardcoded to never include a score field, regardless of role |
| Risk engine call | Backend only includes biometric fields in the history payload if `biometric_consent = true` for that person |
| `GET /alerts`, `GET /alerts/{id}`, `GET /alerts/{id}/notes` (individual alerts + factors + explicit note detail) | Requires `role = welfare_officer` and own-unit target; individual alert/detail/note access is written to `access_logs`. List/detail responses never include note text. |
| `POST /alerts/{id}/log` (human workflow outcome) | Requires `role = welfare_officer` and own-unit target; logs the intervention and accountability record. |
| `GET /unit-summary` (aggregates) | Requires `role = commander`; query is aggregate-only at the SQL level — individual `person_id`s are never in the response payload, so there's no field to accidentally leak |
| Any endpoint returning personnel data | Backend checks role on every request; there is no "trusted frontend" — the dashboard enforces nothing on its own |

## Why the Dashboard Is One Responsive App

Same layout shell, same design system, same login flow — the only thing that changes is which API endpoints the logged-in role is allowed to call and which components render with that data. Commander, Welfare Officer, and Personnel are all served by the same responsive dashboard app, including the Personnel self-check-in view.

## Why Responsive Design Satisfies the Mobile Requirement

The dashboard's responsive Personnel view satisfies the PS's "mobile-based" requirement through a phone-friendly web experience, without a separate mobile app or folder.
