"""Threshold, consent, missing-data, and fail-closed engine tests."""

import unittest
from datetime import date, timedelta

from risk_engine.recommendations import suggested_tier
from risk_engine.scoring import (
    MAX_SOURCE_DATA_AGE_DAYS,
    compute_risk,
)


START = date(2026, 1, 1)


def dated_history(
    *,
    days: int = 60,
    duty_hours: list[int] | None = None,
    checkin_days: list[int] | None = None,
    mood_scores: list[int] | None = None,
    biometric_consent: bool = False,
    biometric_hr: list[int] | None = None,
) -> dict:
    """Build a deterministic history anchored at ``START``."""

    duty_hours = duty_hours or [8] * days
    checkin_days = checkin_days if checkin_days is not None else [6, 13, 20, 27, 34, 41, 48, 55]
    if mood_scores is None:
        mood_scores = [4] * len(checkin_days)
    history = {
        "person_id": "p_test",
        "days_of_history": days,
        "duty_cycles_recorded": len(duty_hours),
        "duty_records": [
            {
                "date": (START + timedelta(days=index)).isoformat(),
                "hours": hours,
                "deployment_type": "routine",
            }
            for index, hours in enumerate(duty_hours)
        ],
        "checkins": [
            {
                "timestamp": f"{(START + timedelta(days=index)).isoformat()}T12:00:00Z",
                "mood_score": mood_scores[position],
            }
            for position, index in enumerate(checkin_days)
        ],
        "biometric_consent": biometric_consent,
        "biometric_records": [],
    }
    if biometric_hr is not None:
        history["biometric_records"] = [
            {
                "date": (START + timedelta(days=index)).isoformat(),
                "resting_hr": heart_rate,
            }
            for index, heart_rate in enumerate(biometric_hr)
        ]
    return history


class ThresholdTests(unittest.TestCase):
    """Verify strict flag and tier boundaries."""

    def test_tier_is_empty_at_or_below_two(self) -> None:
        self.assertIsNone(suggested_tier(0.0))
        self.assertIsNone(suggested_tier(1.9))
        self.assertIsNone(suggested_tier(2.0))

    def test_tier_is_present_only_above_two(self) -> None:
        self.assertEqual(suggested_tier(2.001), "informal_checkin")
        self.assertEqual(suggested_tier(3.0), "structured_conversation")
        self.assertEqual(suggested_tier(4.0), "referral")

    def test_flagged_result_always_has_tier_and_unflagged_never_does(self) -> None:
        histories = [
            dated_history(),
            dated_history(duty_hours=[8] * 39 + [15] * 21),
            dated_history(
                checkin_days=[6, 13, 20, 27, 34],
                mood_scores=[4, 4, 4, 4, 4],
            ),
        ]
        for history in histories:
            result = compute_risk(history)
            if result.flagged:
                self.assertGreater(result.score or 0.0, 2.0)
                self.assertIsNotNone(result.suggested_tier)
            else:
                self.assertLessEqual(result.score or 0.0, 2.0)
                self.assertIsNone(result.suggested_tier)


class ColdStartContractTests(unittest.TestCase):
    """Verify cold-start results are scoreless and factorless."""

    def test_cold_start_has_no_score_flag_factors_or_tier(self) -> None:
        result = compute_risk(
            {
                "person_id": "p_cold",
                "days_of_history": 13,
                "duty_cycles_recorded": 12,
                "duty_records": [
                    {
                        "date": (START + timedelta(days=index)).isoformat(),
                        "hours": 15,
                        "deployment_type": "high_stress_posting",
                    }
                    for index in range(13)
                ],
            }
        )

        payload = result.to_dict()
        self.assertEqual(result.status, "baseline_building")
        self.assertIsNone(result.score)
        self.assertIsNone(result.display_score)
        self.assertFalse(result.flagged)
        self.assertEqual(result.factors, [])
        self.assertIsNone(result.suggested_tier)
        self.assertNotIn("suggested_tier", payload)
        self.assertEqual(payload["score"], None)
        self.assertEqual(payload["factors"], [])


class ConsentAndMissingDataTests(unittest.TestCase):
    """Verify explicit consent gating and neutral missing signals."""

    def test_biometrics_require_explicit_consent(self) -> None:
        hr = [70] * 39 + [100] * 21
        without_consent = dated_history(
            biometric_consent=False,
            biometric_hr=hr,
        )
        with_consent = dated_history(
            biometric_consent=True,
            biometric_hr=hr,
        )

        ignored = compute_risk(without_consent)
        included = compute_risk(with_consent)

        self.assertNotIn(
            "resting_heart_rate",
            {factor.factor for factor in ignored.factors},
        )
        self.assertIn(
            "resting_heart_rate",
            {factor.factor for factor in included.factors},
        )

    def test_consent_revocation_excludes_biometrics_without_creating_factor(self) -> None:
        hr = [70] * 39 + [100] * 21
        consented = dated_history(biometric_consent=True, biometric_hr=hr)
        revoked = {**consented, "biometric_consent": False}

        before = compute_risk(consented)
        after = compute_risk(revoked)

        self.assertIn(
            "resting_heart_rate",
            {factor.factor for factor in before.factors},
        )
        self.assertNotIn(
            "resting_heart_rate",
            {factor.factor for factor in after.factors},
        )
        self.assertNotIn(
            "biometric_consent",
            {factor.factor for factor in after.factors},
        )
        self.assertFalse(after.flagged)

    def test_missing_checkins_do_not_invent_gap_or_other_factors(self) -> None:
        history = dated_history()
        history["checkins"] = []

        result = compute_risk(history)

        self.assertEqual(result.status, "scored")
        self.assertEqual(result.factors, [])
        self.assertFalse(result.flagged)

    def test_persistent_gap_after_existing_checkins_is_modeled(self) -> None:
        history = dated_history(checkin_days=[6, 13, 20, 27, 34])
        result = compute_risk(history)

        self.assertIn(
            "checkin_gap_days",
            {factor.factor for factor in result.factors},
        )

    def test_recent_checkin_resets_gap_without_becoming_mood_signal(self) -> None:
        history = dated_history(
            checkin_days=[6, 13, 20, 27, 34, 59],
            mood_scores=[4, 4, 4, 4, 4, 4],
        )
        result = compute_risk(history)

        self.assertNotIn(
            "checkin_gap_days",
            {factor.factor for factor in result.factors},
        )

    def test_free_text_notes_never_change_score_or_factors(self) -> None:
        history = dated_history(checkin_days=[6, 13, 20, 27, 34], mood_scores=[4, 4, 4, 4, 4])
        baseline = compute_risk(history)

        with_notes = dated_history(duty_hours=[8] * 39 + [15] * 21)
        plain = compute_risk(with_notes)
        noted = {**with_notes, "checkins": [
            {**checkin, "note": "I feel overwhelmed and exhausted today"}
            for checkin in with_notes["checkins"]
        ]}
        with_free_text = compute_risk(noted)

        self.assertEqual(baseline.status, "scored")
        self.assertEqual(plain.score, with_free_text.score)
        self.assertEqual(plain.flagged, with_free_text.flagged)
        self.assertEqual(
            [factor.to_dict() for factor in plain.factors],
            [factor.to_dict() for factor in with_free_text.factors],
        )


class FailClosedTests(unittest.TestCase):
    """Verify stale or unavailable data produces no inferred signal."""

    def test_stale_data_fails_closed_for_evaluated_on_argument(self) -> None:
        history = dated_history(
            days=60,
            duty_hours=[8] * 39 + [15] * 21,
        )
        latest_date = START + timedelta(days=59)
        evaluated_on = latest_date + timedelta(
            days=MAX_SOURCE_DATA_AGE_DAYS + 1
        )

        result = compute_risk(history, evaluated_on=evaluated_on)

        self.assertEqual(result.status, "data_unavailable")
        self.assertIsNone(result.score)
        self.assertIsNone(result.display_score)
        self.assertFalse(result.flagged)
        self.assertEqual(result.factors, [])
        self.assertIsNone(result.suggested_tier)

    def test_stale_data_fails_closed_from_history_mapping(self) -> None:
        history = dated_history(
            days=60,
            duty_hours=[8] * 39 + [15] * 21,
        )
        history["evaluated_on"] = (
            START + timedelta(days=59 + MAX_SOURCE_DATA_AGE_DAYS + 1)
        ).isoformat()

        result = compute_risk(history)

        self.assertEqual(result.status, "data_unavailable")
        self.assertIsNone(result.score)
        self.assertFalse(result.flagged)

    def test_unavailable_records_fail_closed_even_above_floor(self) -> None:
        result = compute_risk(
            {
                "person_id": "p_missing",
                "days_of_history": 30,
                "duty_cycles_recorded": 4,
                "duty_records": [],
                "leave_records": [],
                "checkins": [],
            }
        )

        self.assertEqual(result.status, "data_unavailable")
        self.assertIsNone(result.score)
        self.assertFalse(result.flagged)
        self.assertEqual(result.factors, [])


if __name__ == "__main__":
    unittest.main()
