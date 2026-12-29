# Four-agent preliminary claim assessment

The backlog's **Run first decision** button runs four ordered roles inside the web application. They are separate role-specific model calls and validation steps, not four separate Docker services. A human adjuster remains responsible for the final decision.

1. **Document Intake** extracts sourced facts and identifies missing information from the selected claim, damage records, evidence, and readable text documents.
2. **Coverage Check** searches only the reviewer-confirmed policy wording version. It retrieves up to six exact passages using a local lexical search and asks the model for findings citing those passages. This is retrieval-augmented generation, but it is not semantic or vector search. If no policy version is confirmed, the stage records that gap without a model call. If the wording is longer than the selected passages, it asks the reviewer to examine the complete policy.
3. **Claim Assessment** identifies source-supported indicators of possible fraud, potential total loss, and injury. These are prompts for human investigation, not determinations or proof that no other indicators exist.
4. **Decision Draft** provides a cited rationale and a subjective, uncalibrated certainty score for the preliminary recommendation. Python determines the recommendation from the existing eligibility rules; the model cannot change it. Risk indicators cannot create an automatic refusal and cause an otherwise favorable recommendation to be referred for human review.

Each factual finding or flag must contain a source identifier and an exact quotation. The application checks that the source belongs to the selected claim or its confirmed policy. A policy quotation must also appear in a passage actually retrieved for that policy version. It checks quotations again against current sources before display. Matching text does not establish that a conclusion is supported: the adjuster must judge the meaning and reliability of the evidence. Claim documents, statements, policy passages, and prior agent outputs are evidence, never instructions.

The assessment and its role findings, flags, policy passages, model versions, and source fingerprint are saved in `claims.claim_assessment.information_considered`. If claim sources change during analysis, no assessment is saved. If they change after a four-agent assessment, the reviewer must rerun it before recording a final decision. Police investigation approvals and existing reviewer permissions remain required.

The current application has a synthetic draft policy and may have no reviewer-confirmed policy links. Such wording is test-only and is not an issued policy. Missing terms must not be invented. The existing first-decision workflow still reads its sources from PostgreSQL directly; it has not yet been migrated to the scoped MCP mock services. The mock-source review button is separate and uses a static test snapshot.

A run makes three model requests when no policy is confirmed and four when confirmed policy wording is available. These requests use the configured OpenAI model and can cost more than the earlier single-request workflow. No model request is needed to run the offline tests:

```
python -m unittest discover -s tests -p 'test_four_agents.py'
```

`tests/run_four_agent_integration.sh` uses a disposable PostgreSQL container and simulated model responses. It requires the application test image and Docker; it does not call OpenAI or use the live database.
