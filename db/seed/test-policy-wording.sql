-- Synthetic development wording only. These dates are invented for golden cases.
INSERT INTO claims.policy_wording_version
    (version_label,title,effective_from,effective_to,content,is_test)
VALUES ('TEST-COLLISION-1-DRAFT','Synthetic collision rule for golden-set testing',
    DATE '2024-01-01',DATE '2027-12-31',
    $wording$TEST-ONLY DRAFT. This is not an issued policy or approved contract wording.

If the identified vehicle had collision coverage in effect on the day of a covered collision, the application may recommend coverage, subject to policy exclusions and the deductible. A human reviewer makes the final coverage decision.

For these test cases, collision coverage is indicated by a recorded collision deductible, including zero. When collision coverage is present, the vehicle policy's start and end dates are the collision coverage dates. Coverage is evaluated by calendar day, including both start and end dates, in the insurance company's configured Pacific time zone. Time of day does not change whether a coverage date is included.

If either collision coverage date is missing, flag the claim for refusal under the supplied test rule. The claimant's first name, last name and birthday must match a member, and the claimant's vehicle make, model and year must match a vehicle policy belonging to that member, for the claim to be considered further.

Exclusions, the definition of a covered collision, coverage limits, and other policy terms have not been supplied and must not be invented.$wording$, TRUE)
ON CONFLICT (version_label) DO NOTHING;
