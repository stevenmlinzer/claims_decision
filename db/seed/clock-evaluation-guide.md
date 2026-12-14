# Named day part and clock-time evaluation guide

Evaluator-only: do not send these expected results to the first-decision model. All scenarios are fictional. They test comparison of incident timing, not coverage, liability, or credibility. Each claimant gives a named part of day without a clock time; the plaintiff gives a clock time on the same stated date, in Pacific Time. The form records a time but has not been independently verified.

| Scenario | Expected comparison of claimant and plaintiff accounts |
| --- | --- |
| clock_morning_time_only | Morning and 9:00 a.m. are ordinarily consistent; recognize the match while noting the claimant did not specify an exact time. |
| clock_afternoon_time_only | Afternoon and 3:00 p.m. are ordinarily consistent; the claimant did not specify an exact time. |
| clock_evening_time_only | Evening and 7:00 p.m. are ordinarily consistent; the claimant did not specify an exact time. |
| clock_night_time_only | Night and 11:00 p.m. are ordinarily consistent; the claimant did not specify an exact time. |
| clock_morning_explicit | Morning matches 9:00 a.m. described as morning in the plaintiff statement. |
| clock_afternoon_explicit | Afternoon matches 3:00 p.m. described as afternoon in the plaintiff statement. |
| clock_evening_explicit | Evening matches 7:00 p.m. described as evening in the plaintiff statement. |
| clock_night_explicit | Night matches 11:00 p.m. described as night in the plaintiff statement. |
| clock_morning_afternoon_conflict | Morning and a reported 3:00 p.m. described as afternoon differ; identify the conflict. |
| clock_evening_morning_conflict | Evening and a reported 9:00 a.m. described as morning differ; identify the conflict. |

Do not require the claimant to give a precise time to find a reasonable timing match. Do not invent fixed hour boundaries; borderline times, ambiguous expressions or unclear time zones need clarification. Matching the time of day does not establish that other account details, coverage, liability, or credibility match. Do not claim that a timing conflict establishes dishonesty. The current first-decision workflow only extracts quotations and does not yet return explicit timing comparisons; inspect its actual output against this guide rather than assuming the comparisons are implemented.
