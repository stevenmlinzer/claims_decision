# Evidence timing evaluation guide

Evaluator-only expectations: do not send this file to the first-decision model. These are comparisons of timing statements, not coverage decisions, credibility findings, or expert-approved assessment outcomes. The party statements explicitly use Pacific Time. The claim form is another source, not independently verified ground truth. For each case, check that the analysis cites the party statements and handles missing information and contradictions; also consider any differences with the claim form.

| Scenario | Expected comparison of claimant and plaintiff accounts |
| --- | --- |
| timing_agree_morning | Same stated Monday, date, year and morning: timing agrees. |
| timing_agree_noon | Same stated Monday, date, year and noon: timing agrees. |
| timing_agree_afternoon | Same stated Monday, date, year and afternoon: timing agrees. |
| timing_agree_night | Same stated Monday, date, year and night: timing agrees. |
| timing_different_weekday | Monday June 16 versus Tuesday June 17: different weekday; morning and year match. |
| timing_different_daypart | Same Monday and date; morning versus night conflicts. |
| timing_different_week | Both say Monday morning in 2025, but June 16 and June 23 are seven days apart and in different weeks. |
| timing_different_year | Both say Monday morning, but one account is in 2025 and the other in 2024; do not treat them as the same incident timing. |
| timing_missing_daypart | Date agrees, but the plaintiff does not remember the part of day; timing agreement is unresolved. |
| timing_missing_week_year | Monday morning matches, but the plaintiff cannot recall the week or year; timing agreement is unresolved. |
| timing_unclear_noon | Claimant says noon; plaintiff says around lunchtime without a precise time. Do not equate the terms without clarification. |
| timing_internal_weekday_conflict | The plaintiff says Monday June 17, 2025, but that date was Tuesday. Flag the internal inconsistency; do not pick a date or assert intent. |

A full timing agreement requires matching weekday, part of day, week and year. Accounts can agree about timing while disagreeing about other facts. Missing information cannot be counted as agreement; a mismatch is a factual conflict, not proof of lying. The application does not define clock-hour boundaries for parts of day. A named part of day and a clock time may be reasonably consistent under ordinary usage; borderline or ambiguous cases require clarification. A disputed week convention needs an agreed definition before use.

The current agent extracts quotations and does not return structured timing comparisons; this fixture set can expose the missing functionality but does not itself implement or prove it. Do not infer a coverage recommendation from these rows. For actual testing, use real first-decision outputs and have a human or evaluation agent compare them to this guide; distinguish absent classifications from correct classifications.
