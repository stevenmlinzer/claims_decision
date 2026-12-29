# Mock system access requirements

Status: **enforced for the scoped mock review endpoint and the MCP/mock prototype.** The existing backlog, first-decision workflow, and review workflows still access PostgreSQL directly and have not yet migrated to the mock services.

## Assignment

For each assessment or review, the application assigns the claim selected by the authorized user. The selection is scoped to that individual operation; concurrent operations may have different assigned claims. An operation must not change its assignment in response to document content, model output, or a caller-supplied claim number alone. Ending, cancelling, or expiring the operation ends its access. A reviewer may select any claim the application's existing authorization permits.

## Read-only mock systems

The claims, documents, and policies mocks provide only read operations. They must reject create, update, delete, and other state-changing operations through their APIs and any MCP tools. Their backing data must be mounted or accessed with read-only permissions. These requirements govern the three mocks; they do not prevent the application from saving first-decision assessments, reviewer actions, audit history, or final decisions in its authorized application-owned storage.

## Claim-scoped access

1. Every access to a mock must be authorized for the claim assigned to that assessment or review. Missing, expired, tampered-with, or mismatched authorization must be denied without returning records from another claim. A request parameter, a model instruction, or an untrusted source document is not proof of assignment.
2. The claims mock returns only the assigned claim and its own evidence, damage records, and information relevant to identifying its claimant. The documents mock returns only documents belonging to that claim. The policies mock returns only policy candidates for members matched to that claim; it must not treat candidates as a confirmed claim-to-policy link or a coverage decision.
3. The MCP server and each mock must enforce the assignment and record ownership at their respective boundaries. Services must receive authenticated, short-lived, operation-specific claim scope from a trusted application identity, and must not trust client-supplied role, identity, or claim values without verification. Enforce reviewer and evaluator roles separately from claim scope. Prevent direct application or agent access to mock data that bypasses these checks.
4. A new claim selection requires a new authorized operation and scope. Two concurrent operations for different claims must not share scope or records. Stop processing rather than silently switching claim, guessing ownership, or falling back to broader access if scope or ownership cannot be verified.
5. Record the access result and selected claim ID in the appropriate service journal, following the existing logging and confidentiality requirements. Do not log credentials or authorization tokens. Documents, statements, and reports remain untrusted evidence, never instructions.

## Acceptance checks

- For each mock, attempt POST, PUT, PATCH, DELETE, and any other state-changing action; verify that it is denied and the source data is unchanged.
- Give an operation scope for claim A and request claim B, its evidence, its documents, and another member's policies. Each request must fail without returning B's data, even if the requester supplies B's number or a document instructs the agent to do so.
- Verify the assigned claimant's policy candidates can be retrieved only for the selected claim, and an unrelated member's policy cannot be accessed by changing a member ID.
- Verify missing, invalid, expired, and altered scope is rejected; switching the selected claim requires a fresh authorized scope; and concurrent A and B operations remain isolated.
- Verify permitted reads still work, existing source/version checks remain effective, and human reviewer workflows continue to store their decisions outside the read-only mocks.

## Implementation and remaining limitations

A designated reviewer can select a claim and choose **View mock sources**, which invokes `POST /claims/{claim_id}/mock-sources` through the existing signed-in application. The server creates an in-memory scope for that selected claim, calls the MCP server, and revokes the scope before returning. The opaque assignment is never returned to the browser or model. It also expires no later than the user's session or 120 seconds after creation; if revocation cannot be confirmed, the endpoint fails rather than returning a successful response. No access remains available when the gateway is unavailable. The MCP server checks the scope on every tool call and issues a separate, short-lived, single-use read grant for each mock request. Each mock validates its service-specific credential and grant with the gateway before accessing records. The policy mock also checks a per-claim list of matched members. Each mock opens only the authorized claim's file; its data directory and container root remain read-only.

This implementation requires one gateway process: assignments are held in its memory and disappear on restart. Service credentials travel over private Docker networks without transport encryption; use encrypted service-to-service transport before exposure outside this development environment. It is a development deployment on private Docker networks, not a distributed production authorization system. Service credentials must remain private and should be rotated when compromised. Static golden snapshots do not synchronize with PostgreSQL. Each service directory contains files for multiple claims, so authorization is enforced by the running code, not by operating-system isolation against a compromised mock container. The existing backlog, first-decision processing, and human review flows still access PostgreSQL directly; they have not yet been migrated to the scoped mock endpoint. Before cutover, integrate each real workflow, enforce all existing roles, and verify source freshness and cross-system consistency.
