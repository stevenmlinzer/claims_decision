# Claim eligibility rule — version 1

Status: initial test guideline; not yet implemented by the application.

## Eligibility

For a claim to be considered for further processing:

1. The claimant's first name, last name, and birthday must match a member's record.
2. The claimant's vehicle make, model, and year must match a vehicle on a policy belonging to that matched member.
3. The matching vehicle policy must have both a `start_date` and an `end_date`. If either or both dates are missing, flag the claim for refusal.

Otherwise, flag the claim for refusal. A flag is a recommendation for human review, not a final denial or a notice to the claimant. The first-decision assessment should identify which comparison failed or could not be completed and the records used.

## Implementation requirements and questions

- The claim table currently has claimant identity fields, but it has no structured fields for the claimant vehicle make, model, or year. Vehicle details must be captured or reliably linked before the vehicle comparison can be implemented.
- The policy table stores the member ID and car make, model, and year. Match the vehicle to a policy belonging to the matched member; a matching car on someone else's policy is not enough.
- The existing membership flag compares first and last names after trimming and case normalization and compares birthdays exactly. It does not check the vehicle.
- Clarify how missing claimant birthdays or vehicle details and multiple matching members or vehicles should be displayed and reviewed. Do not infer fraud or a unique policy from ambiguous records.
- An eligibility match alone does not establish collision coverage or a final coverage decision. Apply policy coverage and other rules separately.
