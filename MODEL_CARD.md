# Welfare-Support Signal Model Card

## Purpose

The risk engine is a synthetic-data prototype for helping a Welfare Officer
notice meaningful changes from one person's own historical pattern. It is a
welfare-support signal, not a diagnosis, disciplinary tool, or fitness-for-duty
decision.

## Inputs and outputs

- Inputs: duty hours, deployment intensity, leave observations, voluntary
  check-in activity and mood responses, plus simulated biometric fields only
  when `biometric_consent` is true.
- Output: `baseline_building` until there are at least 14 history days and 3
  duty-cycle records; otherwise an interpretable score, factors, and a
  suggested human-support tier.
- Every flagged result includes contributing factors. Personnel receive only a
  check-in receipt; individual scores and flags are restricted to Welfare
  Officers, while Commanders receive aggregates only.

## Method and limitations

The model compares recent observations with the same person's baseline using
robust, transparent deviation calculations. It is unsupervised and does not
use fabricated stress, suicide, incident, or clinical labels. Only a strict
`score > 2.0` flags a result; results at or below the threshold carry no
suggested tier. Missing check-ins are treated as missing data and may produce a
separate activity-gap factor after baseline floors are met; they are not
treated as evidence of poor wellbeing. A single unusual period is protected by
the current-window aggregation and explainable thresholding. Optional
free-text check-in notes remain outside automated scoring and are exposed only
through an explicit audited Welfare Officer detail workflow. Simulated
biometric records contribute only while per-person consent is true; revoking
consent excludes them without creating a signal. When dated source data is
older than 7 days relative to the reference date, or is unavailable, the engine
returns fail-closed `data_unavailable` and the backend stores no new result,
preserving any last-known state and timestamp for authorized operators.

The data is entirely synthetic, so this prototype reports scenario behavior,
not clinical accuracy, fairness, or real-world predictive performance. Human
review is required before any welfare action, and no automated decision should
be made from the signal alone.

## Demo validation

The deterministic scenario tests cover stable baseline, workload escalation,
deployment/recovery imbalance, voluntary wellness decline, false-positive
protection, cold start, strict threshold/tier alignment, biometric consent
gating and revocation, missing data, and stale/unavailable fail-closed behavior.
The integration tests exercise the full API seam from Personnel check-in
receipt through latest-flagged alert refresh, audited note detail, Welfare
Officer follow-up and closure, newer-result reappearance, cross-role/unit
rejection, and Commander aggregate-only output in a disposable SQLite copy
without manual database edits.
