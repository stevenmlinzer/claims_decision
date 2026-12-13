# Collision coverage rule — version 1

Status: initial test rule; subject to review and expansion before production use.

## Rule

If the identified vehicle had collision coverage in effect at the time of a covered collision, recommend coverage, subject to the policy’s exclusions and deductible.

Collision coverage is present when `claims.mem_policy.collision_deductable_amt` is not `NULL`, including a value of `0`; it is absent when that field is `NULL`. When collision coverage is present, the associated policy’s `start_date` and `end_date` are the collision coverage dates. If either or both of the vehicle’s collision coverage dates are missing, recommend rejection (the `do_not_cover` outcome). The first-decision assessment is a recommendation for a human reviewer, who makes the final decision.

## Evidence and explanation

The assessment should identify the vehicle and applicable collision coverage, compare the accident time with that coverage's dates, identify the collision facts and relevant policy provisions, and report any exclusions, deductible, conflicting evidence, and missing information. Cite the records used. A deductible affects payment; it does not by itself prove that coverage is absent.

## Implementation notes and open questions

- Use `claims.mem_policy.start_date` and `claims.mem_policy.end_date` as the collision coverage dates when collision coverage is present. The schema does not link a claim directly to a vehicle or policy; do not assume those relationships without confirmation.
- A non-`NULL` `collision_deductable_amt`, including zero, indicates collision coverage; `NULL` indicates it is absent.
- Clarify how to handle an unidentified policy or unavailable record, whether start and end timestamps are inclusive, and which timezone applies.
- The definition of a covered collision and its exclusions still need policy language. When the applicable record, collision facts, or exclusions cannot be determined, the rule is incomplete; identify the gap for human review rather than inventing a policy term. This does not override the explicit missing-coverage-dates rule above.
- The application does not yet execute this rule. Approved policy wording and jurisdiction-specific review are needed before production use.
