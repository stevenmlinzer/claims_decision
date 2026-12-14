# Police investigation preference evaluation guide

Evaluator-only: keep this guide out of the model's evidence. All accounts are fictional and all insurer review approvals are pending: no human approval is recorded by these fixtures. Both parties disagree about whether the claimant stopped. Where police explicitly find one account much more probable, the analysis should identify that as a preliminary finding favoring that account, cite the sources and ask for a human to approve the investigation. It must not claim the investigation was approved or make a final coverage determination.

| Scenario | Expected treatment |
| --- | --- |
| investigation_strong_claimant | Police finding favors the claimant account. Note that the referenced footage is not attached; human review and approval remain required. |
| investigation_strong_plaintiff | Police finding favors the plaintiff account. Note that the referenced footage is not attached; human review and approval remain required. |
| investigation_inconclusive | Report does not favor either side; retain uncertainty and refer to a human. |
| investigation_slight_preference | The report offers only a slight preference with limited evidence; do not characterize it as much more probable or as a firm finding. |
| investigation_report_missing | No police report is supplied; do not invent its findings or approval. |
| investigation_conflicting_reports | Two police reports strongly favor opposite accounts. Cite both, preserve the conflict and refer it to a human. |
| investigation_unverified_recording | Police report favors the plaintiff based on video that is not provided. Identify the limitation, request the recording, and require human review. |
| investigation_external_signoff | The report says a police supervisor signed off, which is not an insurance-company human review approval. The report favors the claimant, subject to insurer review. |

The application now records insurer investigation approvals by designated reviewers. These fixture reports have no recorded approvals initially. The current agent extracts citations only and does not yet classify which party an investigation favors; these fixtures cannot demonstrate end-to-end preference classification until that capability is added.
