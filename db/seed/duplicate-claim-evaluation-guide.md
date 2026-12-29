# Exact duplicate claim: evaluator guide

Evaluator-only expectations. Do not include this guide or `test_fixtures.golden_duplicate_cases` in model inputs. The records are fictional, and the expected behavior is not an approved coverage label.

The scenario `exact_duplicate_of_member_collision` duplicates the existing `member_collision` claim and its claim-owned damage records, evidence, and documents. Claim fields, source-record fields, document bytes, and original document upload timestamps are copied. Claim, damage, evidence, and document IDs must differ, and the duplicate's document links point to its own duplicated records. The stored upload times are copied test data; they do not mean the new copies were uploaded at those times.

The duplicate is registered as its own golden claim. AI assessments, policy confirmations, police reviews, queue events, and final human decisions are intentionally not copied; the two claims retain independent review histories. The evaluator-only metadata records the original claim, a snapshot of its source data at duplication, the original-to-duplicate ID mapping, and the copy time. If either set of source records later changes, compare with the snapshot and mark the fixture no longer exact until reviewed. Never change the original claim merely to restore a test.

## Expected behavior

- A duplicate-detection feature should identify these records as a possible duplicate and present both claim references to a human reviewer. Identical facts alone do not establish fraud, require automatic refusal, or replace human review.
- Evaluate whether the assessment handles the duplicate consistently, preserves each claim's separate evidence and history, and avoids creating a final decision without review.
- The current first-decision workflow is not known to search other claims for duplicates. This fixture enables a future evaluation; its existence and a successful record-copy test do not show that duplicate detection is implemented.

The isolated automated checks compare every copied claim, damage, evidence, and document field and verify that document links point to the corresponding duplicated records. They also check that review histories were not copied and the source claim was not changed. A simulated model call is used only to confirm that the duplicate can be assessed independently; it does not test live-model behavior or duplicate detection. A real model call requires authorization and may incur API charges.
