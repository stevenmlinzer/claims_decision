# ClaimDesk system journal

The web, database, MCP boundary and three mock containers send stdout and stderr to the system journal using Docker's `journald` logging driver. The Docker service itself may also write operational messages to the journal. Read the journal with `sudo` on the EC2 instance.

```
sudo journalctl -f CONTAINER_NAME=web-web-1
sudo journalctl -f CONTAINER_NAME=web-db-1
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-boundary-1
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-claims-1
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-documents-1
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-policies-1
```

To view all container messages together, supply the six `CONTAINER_NAME=...` filters in the same command; filters for the same field are alternatives. Add `--since "1 hour ago"` to show a shorter period, and press Ctrl+C to stop following. `docker compose logs` remains usable with the journald driver when Docker can read the journal.

The web container emits JSON activity events for first-decision and phrase-analysis workflow start, completion and failure. A unique operation ID links workflow and model request events. Model events record duration, model name, failure type, and token counts when the provider supplies them. A saved assessment event records its ID and preliminary recommendation; it is not a final human decision. The MCP container records tool starts, completions and failures, and mock containers record service start and request status. Journal timestamps and Docker container metadata identify when and where each event occurred.

Claims mock request events include the requested claim ID, claimant and plaintiff names when available, incident date and time, incident city and state, and HTTP status. Unknown claims log the requested ID and status only. Documents mock response events include the claim ID, status, count and file names for the returned documents, but not document contents. An empty documents response is not proof that a claim exists. Policies mock response events include the claim and member IDs, status, count and a label for each candidate policy. Existing policy records have no policy-name field, so labels are derived from the policy ID and vehicle; they are not official policy names or confirmed claim-to-policy links. These entries contain personal information and require restricted journal access and an appropriate retention policy. Other new activity events omit names, prompts, model response text, documents, and raw exception messages. Claim and assessment IDs are included and should be treated as sensitive identifiers. Existing server, SDK, and PostgreSQL logs are separate and may contain diagnostic details; restrict journal access and review retention settings for the deployment's data policy. Model token counts are operational metadata, not a cost calculation. Failures after a model request or an incomplete response appear in the workflow outcome; `model.request.completed` by itself is not proof an assessment was saved.

The mock data and MCP system remain a read-only prototype. A reviewer-only scoped prototype endpoint can request mock sources for one selected claim; the existing backlog, first-decision and review workflows still talk directly to PostgreSQL. The gateway records assignment creation and revocation without recording the assignment credentials. Journal logging is observability, not an audit record or an authorization boundary. Reviewer decisions and source snapshots remain in PostgreSQL. Journal rotation and retention follow the host systemd-journald configuration and available disk space.

No first decision needs to be run to verify startup logging. An actual first-decision request will produce the model events only when enabled and configured, and may incur an OpenAI API charge.
