# First-decision integration (development)

This prepares a preliminary assessment using OpenAI's Responses API. The agent uses the project guideline files, retrieves the selected claim, matching members and policies, damage records, evidence and supported documents, and saves the assessment in `claims.claim_assessment`. A human makes the final decision. The model's certainty score is a subjective, uncalibrated estimate.

The feature is disabled by default. Set the following values in the existing ignored `.env` file on the server, without removing the database password:

```
OPENAI_API_KEY=<your secret key>
OPENAI_MODEL=gpt-4.1-mini
FIRST_DECISION_ENABLED=true
```

Replace the placeholder locally; do not paste the key into chat or check `.env` into Git. Restrict the `.env` file permissions. Choose a model available to your OpenAI project; the example supports structured output. Docker Compose passes the values to the web container. Rebuild and start the services to apply code and configuration: `sudo docker compose up -d --build`. The database must already contain migrations 03, 04, 05 and 06. Check your OpenAI project's data controls and usage limits before enabling.

The current web service is publicly accessible without sign-in. Do not set `FIRST_DECISION_ENABLED=true` until network or user access to the application is restricted: otherwise other visitors can trigger API usage and assessments. A server-side key is not an authorization mechanism.

## Current limits

- There is no structured claim-vehicle or claim-policy link. A claim with a matching member is referred for human review; this version does not select a policy or make an active-coverage determination. Nonmatching identity is flagged for refusal as instructed, including missing birthdays. It is not a final denial.
- Only UTF-8 text documents are supported. If a claim contains an unsupported or unreadable document, processing stops without saving an assessment. A reviewer must inspect it manually; PDF and image support are not implemented.
- The model sees claim data and document text; use fictional records until the deployment and data controls are appropriate. Responses are requested with `store=false`, which does not by itself guarantee zero retention; see https://developers.openai.com/api/docs/guides/your-data.
- Evidence and document IDs returned by the model are checked against the claim, but the content of its explanation and citations still needs human review. Unsupported, missing, incomplete, or oversized materials lead to a failure rather than a fabricated assessment.
- Assessment records are retained in the database. There is no workflow yet to record the human's final decision or to evaluate scores against approved gold labels.

## Unverified policy links

The current workflow does not confirm coverage because claims do not yet identify a vehicle and policy. It records a deterministic statement that coverage is not confirmed, while the model selects exact source excerpts that the backend verifies against claim evidence or document text. Earlier assessments are preserved and displayed with a warning because their generated explanations can overstate coverage. Establishing a verified claim-to-policy association and implementing the date and coverage rules remain future work.
