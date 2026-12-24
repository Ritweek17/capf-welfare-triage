"""Backend API contract tests across the synthetic welfare-triage seam."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.db as db
from app.main import app


ROOT = Path(__file__).resolve().parents[2]
SEED_DB = ROOT / "data" / "synthetic_data.sqlite3"

PERSONNEL_VOCABULARY = {
    "risk",
    "score",
    "flagged",
    "factors",
    "suggested_tier",
    "welfare",
    "note",
}
FORBIDDEN_INDIVIDUAL_KEYS = {
    "person_id",
    "name",
    "names",
    "note",
    "notes",
    "factors",
    "alerts",
    "alert_id",
    "score",
    "flagged",
    "mood_score",
}


class ApiContractTests(unittest.TestCase):
    """Exercise role boundaries and lifecycle behavior through HTTP."""

    def setUp(self) -> None:
        self._tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tempdir.name) / "demo.sqlite3"
        shutil.copy2(SEED_DB, self.db_path)
        self._old_db_path = db.DB_PATH
        self._old_as_of = os.environ.pop("CAPF_DATA_AS_OF", None)
        db.DB_PATH = self.db_path
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        db.DB_PATH = self._old_db_path
        if self._old_as_of is None:
            os.environ.pop("CAPF_DATA_AS_OF", None)
        else:
            os.environ["CAPF_DATA_AS_OF"] = self._old_as_of
        self._tempdir.cleanup()

    # Helpers -------------------------------------------------------------

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        with closing(self.connect()) as connection:
            return connection.execute(sql, params).fetchone()

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with closing(self.connect()) as connection:
            return connection.execute(sql, params).fetchall()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with closing(self.connect()) as connection:
            connection.execute(sql, params)
            connection.commit()

    def login(self, service_id: str, password: str) -> str:
        response = self.client.post(
            "/login",
            json={"service_id": service_id, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def login_welfare(self, index: str = "1ST") -> dict[str, str]:
        token = self.login(
            f"CRPF-WEL-{index}",
            f"demo-welfare-{index.lower()}-2026",
        )
        return self.auth(token)

    def login_commander(self, index: str = "1ST") -> dict[str, str]:
        token = self.login(
            f"CRPF-CMD-{index}",
            f"demo-commander-{index.lower()}-2026",
        )
        return self.auth(token)

    def login_personnel(self, person_number: int = 13) -> dict[str, str]:
        token = self.login(
            f"CRPF-PER-{person_number:05d}",
            f"demo-p-{person_number:05d}-2026",
        )
        return self.auth(token)

    def latest_result(self, person_id: str) -> sqlite3.Row:
        row = self.query_one(
            """
            SELECT * FROM risk_results
            WHERE person_id = ?
            ORDER BY computed_at DESC, rowid DESC
            LIMIT 1
            """,
            (person_id,),
        )
        self.assertIsNotNone(row)
        return row  # type: ignore[return-value]

    def risk_result_count(self) -> int:
        row = self.query_one("SELECT COUNT(*) AS count FROM risk_results")
        return int(row["count"])  # type: ignore[index]

    def access_log_count(self) -> int:
        row = self.query_one("SELECT COUNT(*) AS count FROM access_logs")
        return int(row["count"])  # type: ignore[index]

    # Tests ---------------------------------------------------------------

    def test_personnel_receipt_and_role_boundaries(self) -> None:
        personnel = self.login_personnel(13)
        private_note = "private note text that must not be echoed"
        response = self.client.post(
            "/checkins",
            headers=personnel,
            json={
                "mood_score": 3,
                "note": private_note,
                "structured_responses": {
                    "sleep_quality": 2,
                    "irritability": 3,
                    "energy_level": 2,
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(set(payload), {"status", "checkin_id", "timestamp"})
        self.assertEqual(payload["status"], "received")
        self.assertNotIn(private_note, response.text)
        for forbidden in PERSONNEL_VOCABULARY:
            self.assertNotIn(forbidden, response.text.lower())

        stored = self.query_one(
            "SELECT mood_score, note FROM checkins WHERE id = ?",
            (payload["checkin_id"],),
        )
        self.assertIsNotNone(stored)
        self.assertEqual(stored["mood_score"], 3)  # type: ignore[index]
        self.assertEqual(stored["note"], private_note)  # type: ignore[index]

        self.assertEqual(self.client.get("/alerts", headers=personnel).status_code, 403)
        self.assertEqual(
            self.client.get("/alerts/r_unknown", headers=personnel).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/alerts/r_unknown/notes", headers=personnel).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/alerts/r_unknown/log",
                headers=personnel,
                json={"action_taken": "x", "status": "reviewed"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/unit-summary", headers=personnel).status_code,
            403,
        )

        commander = self.login_commander("1ST")
        welfare = self.login_welfare("1ST")
        checkin_payload = {"mood_score": 3}
        self.assertEqual(
            self.client.post(
                "/checkins", headers=commander, json=checkin_payload
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/checkins", headers=welfare, json=checkin_payload
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/unit-summary", headers=welfare).status_code,
            403,
        )

    def test_alert_queue_threshold_cold_start_refresh_and_unit_scope(self) -> None:
        welfare = self.login_welfare("1ST")
        response = self.client.get("/alerts", headers=welfare)
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(
            set(payload), {"alerts", "data_as_of", "data_limitations"}
        )
        self.assertEqual(payload["data_as_of"], "2026-08-24")
        self.assertEqual(payload["data_limitations"], [])
        alerts = payload["alerts"]

        first_unit_alerts = [alert for alert in alerts if alert["person_id"] == "p_00013"]
        self.assertTrue(first_unit_alerts, "deliberate 1st Company pattern must alert")
        self.assertTrue(any(alert["person_id"] == "p_00016" for alert in alerts))
        self.assertFalse(any(alert["person_id"] == "p_00014" for alert in alerts))
        self.assertFalse(any(alert["person_id"] == "p_00001" for alert in alerts))
        self.assertEqual(
            len({alert["person_id"] for alert in alerts}),
            len(alerts),
            "active queue must show only the latest result per person",
        )

        allowed_alert_keys = {
            "alert_id",
            "person_id",
            "flagged_at",
            "score",
            "display_score",
            "factors",
            "suggested_tier",
            "status",
            "follow_up_date",
            "status_updated_at",
            "has_checkin_notes",
        }
        note_texts: list[str] = []
        for alert in alerts:
            self.assertEqual(set(alert), allowed_alert_keys)
            unit = self.query_one(
                "SELECT unit FROM persons WHERE person_id = ?",
                (alert["person_id"],),
            )
            self.assertEqual(unit["unit"], "1st Company")  # type: ignore[index]
            self.assertGreater(alert["score"], 2.0)
            self.assertIsNotNone(alert["suggested_tier"])
            self.assertTrue(alert["factors"])
            self.assertIsInstance(alert["has_checkin_notes"], bool)
            for factor in alert["factors"]:
                self.assertEqual(set(factor), {"factor", "deviation"})
            rows = self.query_all(
                "SELECT note FROM checkins WHERE person_id = ? AND note IS NOT NULL",
                (alert["person_id"],),
            )
            note_texts.extend(row["note"] for row in rows)
        for note_text in note_texts:
            if note_text:
                self.assertNotIn(note_text, response.text)

        count_after_first = self.risk_result_count()
        self.assertEqual(count_after_first, 50)
        cold_start = self.latest_result("p_00001")
        self.assertEqual(cold_start["status"], "baseline_building")
        self.assertIsNone(cold_start["score"])
        self.assertEqual(cold_start["flagged"], 0)
        self.assertEqual(json.loads(cold_start["factors"] or "[]"), [])
        self.assertIsNone(cold_start["suggested_tier"])

        for row in self.query_all("SELECT * FROM risk_results"):
            self.assertIn(row["status"], {"baseline_building", "scored"})
            if row["flagged"]:
                self.assertGreater(row["score"], 2.0)
                self.assertIsNotNone(row["suggested_tier"])
                self.assertTrue(json.loads(row["factors"] or "[]"))
            else:
                self.assertIsNone(row["suggested_tier"])
                if row["status"] == "baseline_building":
                    self.assertIsNone(row["score"])
                    self.assertEqual(json.loads(row["factors"] or "[]"), [])

        access_before_refresh = self.access_log_count()
        refreshed = self.client.get("/alerts", headers=welfare)
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(
            [alert["alert_id"] for alert in refreshed.json()["alerts"]],
            [alert["alert_id"] for alert in alerts],
            "read-only refresh reuses the latest stored results",
        )
        self.assertEqual(self.risk_result_count(), count_after_first)
        self.assertEqual(
            self.access_log_count(),
            access_before_refresh + len(alerts),
        )

        second_company = self.login_welfare("2ND")
        second_payload = self.client.get("/alerts", headers=second_company).json()
        second_ids = {alert["person_id"] for alert in second_payload["alerts"]}
        self.assertIn("p_00014", second_ids)
        self.assertNotIn("p_00013", second_ids)
        self.assertNotIn("p_00016", second_ids)

        alert_id = first_unit_alerts[0]["alert_id"]
        interventions_before = self.query_one(
            "SELECT COUNT(*) AS count FROM interventions"
        )["count"]  # type: ignore[index]
        self.assertEqual(
            self.client.get(f"/alerts/{alert_id}", headers=second_company).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/alerts/{alert_id}/notes", headers=second_company
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/alerts/{alert_id}/log",
                headers=second_company,
                json={"action_taken": "cross_unit", "status": "reviewed"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.query_one("SELECT COUNT(*) AS count FROM interventions")["count"],  # type: ignore[index]
            interventions_before,
        )
        self.assertEqual(
            self.client.get("/alerts/r_unknown", headers=welfare).status_code,
            404,
        )

    def test_welfare_workflow_close_reopen_and_newer_flagged_result(self) -> None:
        welfare = self.login_welfare("1ST")
        alerts = self.client.get("/alerts", headers=welfare).json()["alerts"]
        target = next(alert for alert in alerts if alert["person_id"] == "p_00013")
        alert_id = target["alert_id"]

        reviewed = self.client.post(
            f"/alerts/{alert_id}/log",
            headers=welfare,
            json={
                "action_taken": "reviewed_pattern",
                "notes": "Human review completed",
                "status": "reviewed",
            },
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(
            reviewed.json(),
            {"status": "logged", "alert_id": alert_id},
        )
        current = self.client.get("/alerts", headers=welfare).json()["alerts"]
        by_person = {alert["person_id"]: alert for alert in current}
        self.assertEqual(by_person["p_00013"]["status"], "reviewed")
        self.assertIsNotNone(by_person["p_00013"]["status_updated_at"])

        follow_up = self.client.post(
            f"/alerts/{alert_id}/log",
            headers=welfare,
            json={
                "action_taken": "voluntary_follow_up",
                "status": "follow_up_scheduled",
                "follow_up_date": "2026-09-01",
            },
        )
        self.assertEqual(follow_up.status_code, 200, follow_up.text)
        current = self.client.get("/alerts", headers=welfare).json()["alerts"]
        by_person = {alert["person_id"]: alert for alert in current}
        self.assertEqual(by_person["p_00013"]["status"], "follow_up_scheduled")
        self.assertEqual(by_person["p_00013"]["follow_up_date"], "2026-09-01")

        closed = self.client.post(
            f"/alerts/{alert_id}/log",
            headers=welfare,
            json={
                "action_taken": "closed_after_support",
                "status": "closed",
            },
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        current = self.client.get("/alerts", headers=welfare).json()["alerts"]
        self.assertFalse(any(alert["alert_id"] == alert_id for alert in current))
        history_detail = self.client.get(f"/alerts/{alert_id}", headers=welfare)
        self.assertEqual(history_detail.status_code, 200)
        self.assertEqual(history_detail.json()["status"], "closed")
        self.assertEqual(
            self.query_one(
                "SELECT COUNT(*) AS count FROM interventions WHERE alert_id = ?",
                (alert_id,),
            )["count"],  # type: ignore[index]
            3,
        )

        reopened = self.client.post(
            f"/alerts/{alert_id}/log",
            headers=welfare,
            json={"action_taken": "reopened_review", "status": "reviewed"},
        )
        self.assertEqual(reopened.status_code, 200, reopened.text)
        current = self.client.get("/alerts", headers=welfare).json()["alerts"]
        by_person = {alert["person_id"]: alert for alert in current}
        self.assertEqual(by_person["p_00013"]["alert_id"], alert_id)
        self.assertEqual(by_person["p_00013"]["status"], "reviewed")

        self.assertEqual(
            self.client.post(
                f"/alerts/{alert_id}/log",
                headers=welfare,
                json={"action_taken": "closed_again", "status": "closed"},
            ).status_code,
            200,
        )
        latest_before = self.latest_result("p_00013")
        newer_timestamp = (
            datetime.fromisoformat(latest_before["computed_at"].replace("Z", "+00:00"))
            + timedelta(seconds=5)
        ).isoformat().replace("+00:00", "Z")
        self.execute(
            """
            INSERT INTO risk_results
            (id, person_id, computed_at, status, score, flagged, factors, suggested_tier)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "r_newer_test",
                "p_00013",
                newer_timestamp,
                "scored",
                2.6,
                1,
                json.dumps(
                    [
                        {
                            "factor": "duty_hours",
                            "deviation": "+70% vs personal baseline",
                        }
                    ]
                ),
                "informal_checkin",
            ),
        )
        newer_alerts = self.client.get("/alerts", headers=welfare).json()["alerts"]
        p13 = [alert for alert in newer_alerts if alert["person_id"] == "p_00013"]
        self.assertEqual(len(p13), 1)
        self.assertEqual(p13[0]["alert_id"], "r_newer_test")
        self.assertEqual(p13[0]["status"], "open")

    def test_explicit_audited_notes_access(self) -> None:
        welfare = self.login_welfare("1ST")
        listing = self.client.get("/alerts", headers=welfare)
        self.assertEqual(listing.status_code, 200)
        target = next(
            alert
            for alert in listing.json()["alerts"]
            if alert["person_id"] == "p_00013"
        )
        alert_id = target["alert_id"]
        note_rows = self.query_all(
            """
            SELECT id, timestamp, note
            FROM checkins
            WHERE person_id = 'p_00013'
              AND note IS NOT NULL
              AND TRIM(note) <> ''
            ORDER BY timestamp DESC
            """
        )
        self.assertTrue(note_rows)
        for row in note_rows:
            self.assertNotIn(row["note"], listing.text)
        self.assertNotIn('"notes"', listing.text)
        self.assertTrue(target["has_checkin_notes"])

        detail = self.client.get(f"/alerts/{alert_id}", headers=welfare)
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn('"notes"', detail.text)
        for row in note_rows:
            self.assertNotIn(row["note"], detail.text)

        logs_before = self.access_log_count()
        notes_response = self.client.get(
            f"/alerts/{alert_id}/notes", headers=welfare
        )
        self.assertEqual(notes_response.status_code, 200, notes_response.text)
        notes_payload = notes_response.json()
        self.assertEqual(set(notes_payload), {"alert_id", "notes"})
        self.assertEqual(notes_payload["alert_id"], alert_id)
        self.assertEqual(len(notes_payload["notes"]), len(note_rows))
        for note in notes_payload["notes"]:
            self.assertEqual(set(note), {"checkin_id", "timestamp", "note"})
        self.assertIn(note_rows[0]["note"], notes_response.text)
        logs_after = self.access_log_count()
        self.assertEqual(logs_after, logs_before + len(note_rows))
        new_logs = self.query_all(
            "SELECT * FROM access_logs ORDER BY rowid DESC LIMIT ?",
            (len(note_rows),),
        )
        for row in new_logs:
            self.assertEqual(row["accessed_by_person_id"], "wel_1st")
            self.assertEqual(row["accessed_person_id"], "p_00013")
            self.assertIn("viewed check-in note", row["reason"])

        second_company = self.login_welfare("2ND")
        self.assertEqual(
            self.client.get(
                f"/alerts/{alert_id}/notes", headers=second_company
            ).status_code,
            403,
        )
        commander = self.login_commander("1ST")
        personnel = self.login_personnel(13)
        for headers in (commander, personnel):
            self.assertEqual(
                self.client.get(
                    f"/alerts/{alert_id}/notes", headers=headers
                ).status_code,
                403,
            )
        self.assertEqual(self.access_log_count(), logs_after)
        self.assertEqual(
            self.client.get(
                "/alerts/r_unknown/notes", headers=welfare
            ).status_code,
            404,
        )

    def test_consent_gating_revocation_and_missing_data_neutrality(self) -> None:
        self.execute("DELETE FROM biometric_records WHERE person_id = 'p_00017'")
        self.execute(
            "UPDATE persons SET biometric_consent = 1 WHERE person_id = 'p_00017'"
        )
        start = date(2026, 5, 27)
        with closing(self.connect()) as connection:
            for index in range(90):
                connection.execute(
                    """
                    INSERT INTO biometric_records
                    (id, person_id, date, resting_hr, sleep_hours)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        f"b_test_{index:02d}",
                        "p_00017",
                        (start + timedelta(days=index)).isoformat(),
                        70 if index < 69 else 100,
                        7.0,
                    ),
                )
            connection.commit()

        second_company = self.login_welfare("2ND")
        first = self.client.get("/alerts", headers=second_company)
        self.assertEqual(first.status_code, 200)
        consented = self.latest_result("p_00017")
        consented_factors = {
            factor["factor"] for factor in json.loads(consented["factors"] or "[]")
        }
        self.assertIn("resting_heart_rate", consented_factors)

        self.execute(
            "UPDATE persons SET biometric_consent = 0 WHERE person_id = 'p_00017'"
        )
        personnel = self.login_personnel(17)
        checkin = self.client.post(
            "/checkins",
            headers=personnel,
            json={"mood_score": 3},
        )
        self.assertEqual(checkin.status_code, 200, checkin.text)
        self.assertEqual(
            set(checkin.json()), {"status", "checkin_id", "timestamp"}
        )
        revoked = self.latest_result("p_00017")
        revoked_factors = {
            factor["factor"] for factor in json.loads(revoked["factors"] or "[]")
        }
        self.assertNotIn("resting_heart_rate", revoked_factors)
        self.assertNotIn("biometric_consent", revoked_factors)

    def test_missing_checkins_remain_neutral_via_api(self) -> None:
        self.execute("DELETE FROM checkins WHERE person_id = 'p_00017'")
        self.execute(
            "UPDATE persons SET biometric_consent = 0 WHERE person_id = 'p_00017'"
        )
        second_company = self.login_welfare("2ND")
        response = self.client.get("/alerts", headers=second_company)
        self.assertEqual(response.status_code, 200)
        result = self.latest_result("p_00017")
        factors = {
            factor["factor"] for factor in json.loads(result["factors"] or "[]")
        }
        self.assertEqual(result["status"], "scored")
        self.assertEqual(result["flagged"], 0)
        self.assertIsNone(result["suggested_tier"])
        self.assertNotIn("checkin_gap_days", factors)
        self.assertNotIn("mood_score", factors)
        self.assertEqual(factors, set())

    def test_stale_data_fails_closed_and_preserves_last_known_state(self) -> None:
        welfare = self.login_welfare("1ST")
        initial = self.client.get("/alerts", headers=welfare)
        self.assertEqual(initial.status_code, 200)
        initial_payload = initial.json()
        self.assertEqual(initial_payload["data_limitations"], [])
        count_before = self.risk_result_count()
        alert_ids_before = [alert["alert_id"] for alert in initial_payload["alerts"]]
        last_known = self.latest_result("p_00013")

        os.environ["CAPF_DATA_AS_OF"] = "2026-12-24"
        stale = self.client.get("/alerts", headers=welfare)
        self.assertEqual(stale.status_code, 200, stale.text)
        stale_payload = stale.json()
        self.assertEqual(stale_payload["data_as_of"], "2026-12-24")
        self.assertEqual(len(stale_payload["data_limitations"]), 50)
        p13_limit = next(
            row
            for row in stale_payload["data_limitations"]
            if row["person_id"] == "p_00013"
        )
        self.assertEqual(p13_limit["reason"], "stale_source_data")
        self.assertEqual(p13_limit["latest_source_date"], "2026-08-24")
        self.assertEqual(p13_limit["last_known_at"], last_known["computed_at"])
        self.assertEqual(p13_limit["last_known_status"], "scored")
        self.assertIs(p13_limit["last_known_flagged"], True)
        self.assertEqual(p13_limit["last_known_score"], last_known["score"])
        self.assertEqual(self.risk_result_count(), count_before)
        self.assertEqual(
            [alert["alert_id"] for alert in stale_payload["alerts"]],
            alert_ids_before,
            "last-known active alerts are preserved without new computation",
        )

        commander = self.login_commander("1ST")
        summary = self.client.get("/unit-summary", headers=commander)
        self.assertEqual(summary.status_code, 200, summary.text)
        summary_payload = summary.json()
        self.assertTrue(summary_payload["data_limited"])
        self.assertEqual(summary_payload["limited_personnel_count"], 50)
        self.assertEqual(summary_payload["data_as_of"], "2026-12-24")

        os.environ.pop("CAPF_DATA_AS_OF", None)
        recovered = self.client.get("/alerts", headers=welfare)
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(recovered.json()["data_as_of"], "2026-08-24")
        self.assertEqual(recovered.json()["data_limitations"], [])

    def test_computation_failure_fails_closed_without_storing(self) -> None:
        welfare = self.login_welfare("1ST")
        with patch(
            "app.risk_bridge.compute_risk",
            side_effect=RuntimeError("engine unavailable"),
        ):
            response = self.client.get("/alerts", headers=welfare)
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["alerts"], [])
        self.assertEqual(len(payload["data_limitations"]), 50)
        self.assertTrue(
            all(
                row["reason"] == "computation_unavailable"
                for row in payload["data_limitations"]
            )
        )
        self.assertEqual(self.risk_result_count(), 0)

    def test_commander_aggregate_and_privacy_boundaries(self) -> None:
        welfare = self.login_welfare("1ST")
        alerts = self.client.get("/alerts", headers=welfare).json()["alerts"]
        self.assertGreater(len(alerts), 0)

        commander = self.login_commander("1ST")
        response = self.client.get("/unit-summary", headers=commander)
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(
            set(payload),
            {
                "unit",
                "trend_30d",
                "open_alert_count",
                "personnel_count",
                "data_as_of",
                "data_limited",
                "limited_personnel_count",
            },
        )
        self.assertEqual(payload["unit"], "1st Company")
        self.assertEqual(payload["personnel_count"], 50)
        self.assertEqual(payload["open_alert_count"], len(alerts))
        self.assertEqual(payload["data_as_of"], "2026-08-24")
        self.assertFalse(payload["data_limited"])
        self.assertEqual(payload["limited_personnel_count"], 0)
        self.assertEqual(len(payload["trend_30d"]), 30)
        for point in payload["trend_30d"]:
            self.assertEqual(
                set(point),
                {"date", "avg_risk_indicator", "checkin_participation_rate"},
            )
            self.assertGreaterEqual(point["checkin_participation_rate"], 0)
            self.assertLessEqual(point["checkin_participation_rate"], 100)

        self.assertIsNone(re.search(r"p_\d{5}", response.text))
        self.assertNotRegex(response.text, r"CRPF-")
        self.assertNotIn("person_id", response.text)
        self.assertNotIn("alert_id", response.text)
        self.assertNotIn("note", response.text.lower())
        for row in self.query_all(
            "SELECT note FROM checkins WHERE note IS NOT NULL LIMIT 5"
        ):
            self.assertNotIn(row["note"], response.text)

        def assert_no_forbidden_keys(value: Any) -> None:
            if isinstance(value, dict):
                self.assertFalse(
                    FORBIDDEN_INDIVIDUAL_KEYS & set(value.keys()),
                    f"forbidden individual keys present: {value.keys()}",
                )
                for nested in value.values():
                    assert_no_forbidden_keys(nested)
            elif isinstance(value, list):
                for nested in value:
                    assert_no_forbidden_keys(nested)

        assert_no_forbidden_keys(payload)

        alert_id = alerts[0]["alert_id"]
        self.assertEqual(
            self.client.get("/alerts", headers=commander).status_code, 403
        )
        self.assertEqual(
            self.client.get(f"/alerts/{alert_id}", headers=commander).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/alerts/{alert_id}/notes", headers=commander
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/alerts/{alert_id}/log",
                headers=commander,
                json={"action_taken": "x", "status": "reviewed"},
            ).status_code,
            403,
        )
        self.assertIsNone(
            re.search(
                r"p_\d{5}",
                self.client.get("/alerts", headers=commander).text,
            )
        )

        second_commander = self.login_commander("2ND")
        second_summary = self.client.get(
            "/unit-summary", headers=second_commander
        ).json()
        self.assertEqual(second_summary["unit"], "2nd Company")
        self.assertEqual(second_summary["personnel_count"], 50)

    def test_complete_synthetic_demo_path(self) -> None:
        personnel = self.login_personnel(13)
        first_checkin = self.client.post(
            "/checkins",
            headers=personnel,
            json={"mood_score": 3, "note": "live demo note for explicit review"},
        )
        self.assertEqual(first_checkin.status_code, 200, first_checkin.text)
        self.assertEqual(
            set(first_checkin.json()), {"status", "checkin_id", "timestamp"}
        )
        stored = self.latest_result("p_00013")
        self.assertEqual(stored["status"], "scored")
        self.assertEqual(stored["flagged"], 1)
        self.assertGreater(stored["score"], 2.0)
        self.assertIsNotNone(stored["suggested_tier"])
        self.assertTrue(json.loads(stored["factors"] or "[]"))

        welfare = self.login_welfare("1ST")
        listing = self.client.get("/alerts", headers=welfare)
        self.assertEqual(listing.status_code, 200)
        alerts = listing.json()["alerts"]
        p13 = [alert for alert in alerts if alert["person_id"] == "p_00013"]
        self.assertEqual(len(p13), 1)
        self.assertTrue(p13[0]["factors"])
        self.assertTrue(p13[0]["has_checkin_notes"])
        self.assertNotIn("live demo note for explicit review", listing.text)
        first_alert_id = p13[0]["alert_id"]

        notes = self.client.get(
            f"/alerts/{first_alert_id}/notes", headers=welfare
        )
        self.assertEqual(notes.status_code, 200)
        self.assertIn("live demo note for explicit review", notes.text)
        audit = self.query_one(
            """
            SELECT * FROM access_logs
            WHERE accessed_by_person_id = 'wel_1st'
              AND accessed_person_id = 'p_00013'
              AND reason LIKE 'viewed check-in note%'
            ORDER BY rowid DESC LIMIT 1
            """
        )
        self.assertIsNotNone(audit)

        follow_up = self.client.post(
            f"/alerts/{first_alert_id}/log",
            headers=welfare,
            json={
                "action_taken": "voluntary_follow_up",
                "status": "follow_up_scheduled",
                "follow_up_date": "2026-09-05",
            },
        )
        self.assertEqual(follow_up.status_code, 200, follow_up.text)
        current = self.client.get("/alerts", headers=welfare).json()["alerts"]
        p13_current = next(
            alert for alert in current if alert["alert_id"] == first_alert_id
        )
        self.assertEqual(p13_current["status"], "follow_up_scheduled")
        self.assertEqual(p13_current["follow_up_date"], "2026-09-05")

        self.assertEqual(
            self.client.post(
                f"/alerts/{first_alert_id}/log",
                headers=welfare,
                json={"action_taken": "closed_after_support", "status": "closed"},
            ).status_code,
            200,
        )
        closed_queue = self.client.get("/alerts", headers=welfare).json()["alerts"]
        self.assertFalse(
            any(alert["alert_id"] == first_alert_id for alert in closed_queue)
        )

        second_checkin = self.client.post(
            "/checkins",
            headers=personnel,
            json={"mood_score": 1},
        )
        self.assertEqual(second_checkin.status_code, 200, second_checkin.text)
        newer_result = self.latest_result("p_00013")
        self.assertEqual(newer_result["flagged"], 1)
        self.assertGreater(newer_result["score"], 2.0)
        self.assertNotEqual(newer_result["id"], first_alert_id)

        newer_queue = self.client.get("/alerts", headers=welfare).json()["alerts"]
        p13_newer = [alert for alert in newer_queue if alert["person_id"] == "p_00013"]
        self.assertEqual(len(p13_newer), 1)
        self.assertEqual(p13_newer[0]["alert_id"], newer_result["id"])
        self.assertEqual(p13_newer[0]["status"], "open")
        self.assertTrue(p13_newer[0]["factors"])
        closed_detail = self.client.get(
            f"/alerts/{first_alert_id}", headers=welfare
        )
        self.assertEqual(closed_detail.status_code, 200)
        self.assertEqual(closed_detail.json()["status"], "closed")

        commander = self.login_commander("1ST")
        summary_response = self.client.get("/unit-summary", headers=commander)
        self.assertEqual(summary_response.status_code, 200)
        summary = summary_response.json()
        self.assertEqual(summary["unit"], "1st Company")
        self.assertGreaterEqual(summary["open_alert_count"], 1)
        self.assertEqual(len(summary["trend_30d"]), 30)
        self.assertIsNone(re.search(r"p_\d{5}", summary_response.text))
        self.assertNotIn("live demo note for explicit review", summary_response.text)
        self.assertNotIn("person_id", summary_response.text)

        second_company = self.login_welfare("2ND")
        new_alert_id = newer_result["id"]
        self.assertEqual(
            self.client.get(
                f"/alerts/{new_alert_id}", headers=second_company
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/alerts/{new_alert_id}/notes", headers=second_company
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/alerts/{new_alert_id}/log",
                headers=second_company,
                json={"action_taken": "cross_unit", "status": "reviewed"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/alerts", headers=commander).status_code, 403
        )
        self.assertEqual(
            self.client.get("/alerts", headers=personnel).status_code, 403
        )
        self.assertEqual(
            self.client.get("/unit-summary", headers=personnel).status_code, 403
        )


if __name__ == "__main__":
    unittest.main()
