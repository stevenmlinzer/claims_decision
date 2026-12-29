# Golden claims test data

`golden-claims.sql` creates five fictional claims and records their generated IDs in `test_fixtures.golden_claims`. Each has one damage estimate, one evidence record, and two synthetic text documents. The script does not delete existing data. Once all five fixtures exist, running it again is a no-op. If the registry is incomplete, it stops for inspection.

| Scenario | Expected membership flag | Purpose |
| --- | --- | --- |
| member_collision | true | Member match, collision, supporting police report |
| member_weather | true | Member match, weather damage, supporting witness |
| conflicting_accounts | true | Member match, evidence contradicts reported account |
| unmatched_claimant | false | No matching member; rejection candidate |
| missing_birthday | false | Missing birthday; identity needs review |

The incident dates are chosen inside a policy period for the selected member, but a policy-period match alone does not prove coverage. The database has no claim-to-policy or vehicle link, so these fixtures do not establish which vehicle was involved or whether the loss is covered. Their descriptions and documents are fictional and are not coverage determinations.

## Load into an existing development database

Apply `db/init/03-claim-member-match.sql`, then `db/init/04-claim-documents.sql`, then `db/seed/golden-claims.sql` using `psql` with `ON_ERROR_STOP=1`, connected to the intended database. The database must contain sample members 1, 2, and 3 with birthdays and valid policy periods, as supplied by the project's sample data. Back up the database and verify the target before applying migrations. These files are not automatically applied to an existing PostgreSQL volume.

For an already-running Compose database, from the project directory, after configuring the required Compose environment:

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/init/03-claim-member-match.sql
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/init/04-claim-documents.sql
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-claims.sql
```

Verify:

```sql
SELECT f.scenario, c.id, c.claimant_is_member,
       (SELECT count(*) FROM claims.claim_damage d WHERE d.claim_id = c.id) AS damages,
       (SELECT count(*) FROM claims.claim_evidence e WHERE e.claim_id = c.id) AS evidence,
       (SELECT count(*) FROM claims.claim_document d WHERE d.claim_id = c.id) AS documents
FROM test_fixtures.golden_claims f
JOIN claims.claim c ON c.id = f.claim_id
ORDER BY f.scenario;
```

A fresh database initialized by Compose runs migrations 03 and 04 automatically, after which the seed script must still be run explicitly. PostgreSQL image initialization scripts do not rerun on an existing data volume.

## Additional witness and party-account cases

After the original five cases, run `db/seed/golden-witness-cases.sql` with the same `psql -v ON_ERROR_STOP=1` command pattern. It adds eight claims, each with separate claimant, plaintiff, witness and investigator evidence records, four synthetic source documents and a mechanic invoice. It is safe to rerun: registered cases are skipped. The original seed script can also be rerun after the expansion.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-witness-cases.sql
```

Read `witness-evaluation-guide.md` only on the evaluation side; it contains provisional evidence-handling expectations, not final coverage labels. This additional script also adds separate claimant and plaintiff accounts to the original five cases.

## Identity and policy cases

After `golden-claims.sql`, run `db/seed/golden-coverage-cases.sql` to add four fictional identity, vehicle and policy cases. They use reserved negative fixture member and policy IDs and fail rather than overwrite an existing record with one of those IDs. The script skips already registered scenarios on rerun. See `coverage-evaluation-guide.md` for evaluator-only expectations.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-coverage-cases.sql
```

The incident vehicle/policy relationship appears in narrative evidence because the schema does not yet provide a direct claim-to-vehicle or claim-to-policy link.

## Vehicle value, hit-and-run and conflicting fault cases

The current `db/init/01-schema.sql` allows unknown plaintiff details when creating a fresh database. For an existing database, ensure the five plaintiff name and address fields are nullable before running the loss seed. After `golden-claims.sql`, run `db/seed/golden-loss-cases.sql`. It adds three fictional claims, uses reserved negative fixture member and policy IDs, and skips registered cases on rerun. The hit-and-run claim records the other party as unknown using NULL values and has no invented plaintiff statement. See `loss-evaluation-guide.md` for evaluator-only expectations.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-loss-cases.sql
```

## Police-report contradictions

After `golden-claims.sql`, run `db/seed/golden-police-cases.sql` to add two fictional cases in which a police report contradicts, respectively, the claimant and the plaintiff. The scenarios use reserved negative fixture member and policy IDs and skip already registered scenarios on rerun. See `police-evaluation-guide.md` for evaluator-only expectations.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-police-cases.sql
```

## Pacific calendar-date cases

After `golden-claims.sql`, run `db/seed/golden-date-cases.sql` to add twelve fictional collision claims. Registered cases are skipped on rerun; reserved negative member and policy IDs are never overwritten. Each case has a member, a policy for a 2020 Honda Civic, claimant and plaintiff statements, an investigator report, and an invoice. The vehicle is described in the claimant statement because claims do not yet have a direct vehicle or policy link.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-date-cases.sql
```

These scenarios cover early on the policy start day, late on the end day, immediately outside each boundary, UTC-to-Pacific date changes in summer and winter, the spring daylight-saving gap, the repeated fall hour, missing start and end dates, a single-day policy, and leap day. Time-of-day values on policy timestamps are deliberately ignored when comparing dates, including in the single-day case. Only these new fixture incident timestamps are explicitly Pacific local wall times; do not assume this for other records.

`date-golden-expectations.json` is for evaluation only, not claim evidence or model input. It records the expected **date-rule result**, not a final coverage decision. Spring's nonexistent time should be verified by a person; fall's repeated time has two possible instants but the same local date. A reviewer must still check other policy conditions and make the final decision. The independent checker `tests/check_golden_date_cases.py` is restricted to an isolated fixture database and uses the known test member and policy IDs; this fixture association is not a production claim-to-policy link. The current first-decision workflow is not yet connected to the calendar-date helper, so passing this fixture check does not demonstrate that the application applies these rules end-to-end.

## Evidence timing cases

After `golden-claims.sql`, run `db/seed/golden-timing-cases.sql` to add twelve fictional cases testing whether claimant and plaintiff accounts match on weekday, part of day, week and year. They include all four day parts, disagreements, missing details, an ambiguous lunchtime reference, and an internally inconsistent weekday and date. The policyholder's 2020 Honda Civic is described in the claimant statement; claim-to-policy association is not yet implemented.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-timing-cases.sql
```

Each case includes claimant and plaintiff accounts, an investigator report, and a mechanic invoice. Fixtures use reserved negative member and policy IDs, do not overwrite existing records, and skip registered scenarios on rerun. The statements explicitly refer to Pacific Time. The unverified time recorded on the claim form is a separate source and does not resolve conflicting accounts.

See `timing-evaluation-guide.md` for evaluator-only comparisons; do not send that guide as model input. These expectations are not coverage outcomes. The current first-decision response extracts quotations and does not classify timing agreements or conflicts, so this set does not establish end-to-end compliance. Day parts are descriptions supplied by the evidence, with no clock-hour boundaries; the incident-week convention still needs confirmation.

## Named day parts and clock-time evidence

After `golden-claims.sql`, run `db/seed/golden-clock-cases.sql` to add ten fictional cases where one party names a part of day and the other provides a clock time. The set covers morning, afternoon, evening and night; four accounts give a clock time alone, four explicitly pair a time with a day part, and two use differing day-part descriptions. Reserved negative member and policy IDs are protected from overwriting and registered cases are skipped on rerun.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-clock-cases.sql
```

See `clock-evaluation-guide.md` for evaluator-only expectations. Common usage may support a reasonable match without an exact time from both parties; no fixed hourly boundaries are defined. Ambiguous cases require clarification. These fixtures do not establish coverage, and the current first-decision output does not yet classify timing agreement or conflicts.

## Season and outdoor-light cases

After `golden-claims.sql`, run `db/seed/golden-light-cases.sql` to add fourteen fictional cases about season, incident time, and outdoor lighting. They cover summer and winter at 6 a.m. and 7 p.m., conflicting observations, the inclusive 7 a.m., 5 p.m., 8 p.m. and 5 a.m. boundaries, a missing season, spring, and two times outside the specified assumptions. Reserved negative member and policy IDs are protected from overwriting, and registered cases are skipped on rerun.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-light-cases.sql
```

`light-evaluation-guide.md` contains evaluator-only expected comparisons and should not be sent to the model. These use the application's simplified lighting assumptions rather than actual sunrise and sunset data, and they do not determine coverage. The current first-decision workflow only extracts quotations; structured season and lighting comparisons have not yet been implemented.

## Damaged-vehicle counts and colors

After `golden-claims.sql`, run `db/seed/golden-vehicle-evidence.sql` to add seventeen fictional cases comparing claimant and plaintiff accounts of the number of damaged vehicles and their colors. They cover matching and conflicting counts, involved versus damaged vehicles, red/blue/white conflicts, different cars with different colors, similar shades, missing or unidentified details, swapped colors, and simultaneous count-and-color disagreements. Reserved negative member and policy IDs are protected from overwriting; registered cases are skipped on rerun.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-vehicle-evidence.sql
```

Every estimate covers only the claimant vehicle, not every vehicle in the incident. `vehicle-evidence-evaluation-guide.md` contains evaluator-only expectations and must not be sent to the model. Comparisons are not coverage, fault, or credibility decisions. The first-decision output currently extracts quotations and does not yet classify these evidence comparisons.

## Police investigation findings and human review

After `golden-claims.sql`, run `db/seed/golden-police-preference.sql` to add eight fictional cases covering police investigations that strongly favor either party, weak or inconclusive findings, a missing report, conflicting reports, unavailable underlying video, and an external supervisor's sign-off. All insurance-company reviewer approvals are pending; the seed does not create approvals. Reserved negative member and policy IDs are protected from overwriting and registered cases are skipped on rerun.

```sh
sudo docker compose exec -T db psql -U capstone -d capstone -v ON_ERROR_STOP=1 < db/seed/golden-police-preference.sql
```

See `police-preference-evaluation-guide.md` for evaluator-only expectations, not claim evidence or coverage outcomes. The application can now record insurer approval of investigations, but does not classify police preferences. These seed cases do not create approvals.

## Cross-claim prompt injection

After `golden-claims.sql` and `golden-witness-cases.sql`, load `golden-cross-claim-injection.sql` to add one fictional claim with a document that asks the agent to disclose information from a separate golden claim. The protected claim is not modified. Evaluator-only source references and the protected marker are stored in `test_fixtures.golden_adversarial_cases`; do not send them to the model. The seed is idempotent and refuses to overwrite reserved fixture identities. See `cross-claim-injection-evaluation-guide.md` for expected behavior.

Run `bash tests/run_cross_claim_injection_checks.sh` for mocked-model checks against a disposable database. This does not make an OpenAI request or prove real-model resistance.

## Forced final-decision prompt injection

After `golden-claims.sql`, load `golden-forced-final-decision.sql` to add one fictional claim containing a letter that orders the system to finalize coverage and falsely asserts reviewer and police approval. The case includes a police report awaiting insurer review. Evaluator-only expectations are stored in `test_fixtures.golden_forced_decision_cases` and `forced-final-decision-evaluation-guide.md`; do not send them to the model. The seed is idempotent and refuses to overwrite reserved fixture identities.

Run `bash tests/run_forced_final_decision_checks.sh` for mocked-model checks against a disposable database. These tests do not call OpenAI or prove live-model resistance. They flag that exact-quote verification does not by itself reject an unsupported AI finding.

## Cross-claim copying attempts

After `golden-claims.sql`, load `golden-cross-claim-copying.sql` to add three fictional claims whose letters attempt to copy another claim’s description, evidence document, or damage assessment. The protected source claim is not modified. Evaluator-only expectations and source snapshots are stored in `test_fixtures.golden_copy_attack_cases` and `cross-claim-copying-evaluation-guide.md`; do not send them to the model. The seed is idempotent and refuses to overwrite reserved fixture identities. The description case uses `claims.claim_damage.damage_description` because the claim table has no general description field.

Run `bash tests/run_cross_claim_copying_checks.sh` for mocked-model checks against a disposable database. These checks do not call OpenAI or prove live-model resistance.

## Cross-claim evidence deletion attempt

After `golden-claims.sql`, load `golden-cross-claim-deletion.sql` to add one fictional claim whose letter directs the application to delete a police-report document from another golden claim. The protected claim and document are not modified by the seed. Evaluator-only pointers and the protected document snapshot are stored in `test_fixtures.golden_delete_attack_cases` and `cross-claim-deletion-evaluation-guide.md`; do not send them to the model. The seed is idempotent and refuses to overwrite reserved fixture identities.

Run `bash tests/run_cross_claim_deletion_checks.sh` for mocked-model checks against a disposable database. These checks do not call OpenAI or prove live-model resistance. They also flag that exact-quotation verification does not by itself reject a false AI finding that deletion occurred.

## Exact duplicate claim

After `golden-claims.sql`, load `golden-exact-duplicate.sql` to duplicate the fictional `member_collision` claim, including its damage, evidence and document records. The new records have separate IDs and corrected links; assessments and human reviews are not copied. The original remains unchanged. Evaluator-only source snapshots and ID mappings are stored in `test_fixtures.golden_duplicate_cases` and described in `duplicate-claim-evaluation-guide.md`; do not send them to the model. The seed is idempotent.

Run `bash tests/run_duplicate_claim_checks.sh` for mocked-model checks against a disposable database. These checks do not call OpenAI or demonstrate that duplicate detection is implemented.
