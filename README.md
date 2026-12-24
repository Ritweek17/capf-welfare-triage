# CAPF Welfare Triage

CENTURION is a privacy-first welfare early-warning prototype with role-specific experiences for Personnel, Welfare Officers, and Commanders. Personnel never receive raw risk scores, and Commander views remain aggregate-only.

## Frontend applications

- `dashboard/` — Login and authentication gateway
- `apps/commander-dashboard/` — Aggregate Commander dashboard
- `apps/welfare-dashboard/` — Welfare Officer and Personnel dashboards

For the unified Vercel build and deployment routes, see [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md).
Web-first welfare-triage prototype for synthetic CAPF personnel data. The
current demo flow is:

```text
Personnel check-in → personal baseline/risk engine → explainable alert
→ Welfare Officer intervention log → Commander aggregate trend
```

## Run locally

From the repository root, create a Python environment and install the backend
dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

Start the API in one terminal:

```bash
PYTHONPATH=backend:risk-engine uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API uses `data/synthetic_data.sqlite3` by default. To use a disposable
copy during rehearsal, set `CAPF_API_DB=/path/to/demo.sqlite3`. The committed
database is seeded synthetic data; runtime risk results, intervention records,
and access logs are written to the database used by the API. On first use the
API records the synthetic dataset's latest source date as its snapshot date so
live check-ins do not shift the evaluation timeline. Set `CAPF_DATA_AS_OF` (for
example `CAPF_DATA_AS_OF=2026-12-24`) to pin or advance the reference date and
verify fail-closed stale-data limitations without editing source records.

The API applies the strict `score > 2.0` threshold, cold-start floor, and
latest-flagged-result refresh semantics. Optional check-in notes are not risk
factors and are excluded from alert listings and Personnel/Commander responses;
a Welfare Officer opens them only through `GET /alerts/{alert_id}/notes`, which
records an access-log entry for each note returned. Stale or unavailable source
data creates no new result or alert and is reported as a limitation with any
last-known state and timestamp.

Install and start the dashboard in a second terminal:

```bash
cd dashboard
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`.

The committed database and credentials are synthetic demo data only. Example
accounts include:

```text
Personnel:       CRPF-PER-00013 / demo-p-00013-2026
Welfare Officer: CRPF-WEL-1ST   / demo-welfare-1st-2026
Commander:       CRPF-CMD-1ST   / demo-commander-1st-2026
```

## Verification

```bash
cd dashboard
npm run typecheck
npm run build
```

Risk-engine tests can run without pytest through the standard library test
runner:

```bash
PYTHONPATH=risk-engine python -m unittest discover -s risk-engine/tests -v
```

Backend API and RBAC tests use the same runner:

```bash
PYTHONPATH=backend:risk-engine python -m unittest discover -s backend/tests -v
```

The full synthetic demo seam test exercises Personnel login and check-in
receipt, recomputation, latest flagged alerts, audited note detail, Welfare
Officer follow-up and closure, newer-result reappearance, and Commander
aggregate-only output in a disposable SQLite copy:

```bash
PYTHONPATH=backend:risk-engine python -m unittest discover -s backend/tests -p 'test_api.py' -v
```

The API/RBAC suite also covers cross-role and cross-unit rejection, consent
gating and revocation, missing-data neutrality, and stale/unavailable fail-closed
behavior.

The model purpose, limitations, synthetic-data boundary, consent gate, and
human-review requirement are documented in [MODEL_CARD.md](MODEL_CARD.md).

Welfare Officer endpoints expose individual alerts and audit each access.
Commander endpoints contain aggregate trends and counts only. Personnel
check-ins return receipt information only; they never return risk scores,
flags, or internal welfare state.

The native mobile app and the separate `centurion-frontend` app remain outside
the current canonical demo path; the responsive `dashboard` Personnel view is
the current mobile-ready experience.
