# ClaimDesk Docker mock systems: read-only prototype

This development prototype has four separate images and containers: claims mock, documents mock, policies mock, and MCP boundary server. It is a separate Docker Compose project from the existing web application. The existing backlog, first-decision, and review workflows continue to use PostgreSQL directly; **the MCP server is not yet their access boundary**. Designated reviewers can select a claim and use **View mock sources** to access that claim's scoped test snapshot. The prototype is read-only and does not run first decisions or save changes.

Each mock has its own private Docker network shared only with the MCP container. None of the four services publishes a host port. The web container reaches only the MCP server through a separate private network. A designated reviewer can use the scoped prototype review endpoint: the application creates a short-lived claim assignment, and the MCP server and mocks enforce it. Credentials are sent over private Docker networks without transport encryption, and the gateway holds assignments in memory. Do not expose these networks; a production deployment needs encrypted service communication and a durable distributed authorization design.

## View and manage containers

On the EC2 instance:

```
cd /home/ubuntu/capstone/mcp-prototype
sudo docker compose ps
sudo docker compose logs --tail=30
```

To build and start this prototype:

```
sudo docker compose up -d --build
```

This Compose project is separate from `/home/ubuntu/capstone/compose.yaml`; its commands do not manage the web or PostgreSQL containers. The application joins the MCP boundary network, so start the mock Compose project before starting the web Compose project on a fresh installation. Services have restart policies. Do not publish ports or attach unrelated containers to the private networks.

## Data

The three service directories under `/home/ubuntu/.local/share/claimdesk-mcp-scoped/by-claim` contain a separate read-only file for each registered golden claim. Each mock opens only the authorized claim's file after its grant is verified. The files are a static snapshot. They contain claim documents and matching member information and should be treated as sensitive. The files are mounted into their respective mocks and are not checked into Git. A snapshot does not stay synchronized with PostgreSQL. It does not include review history, policy confirmations, policy wording versions, or corporate documents. Candidate policies are not confirmed coverage.

`export_golden.py` exports a fresh test snapshot using PostgreSQL `PG*` variables and a read-only, repeatable-read transaction. `prepare_scoped_data.py` validates and splits an exported snapshot into one file per claim and service. Both refuse to overwrite an existing directory. Any replacement or refresh needs an explicit procedure to avoid confusing a reviewer with stale data. The service directories contain multiple claims; access is enforced by the application, gateway and mock code, not by operating-system isolation of a compromised mock container.

## Claims request journal

The claims mock writes a structured journal entry for each claim request. Successful entries include the requested claim number, claimant and plaintiff names when present, incident date and time, city, state, and response status. Unknown claim numbers produce an entry with the number and response status. The journal contains personal information: restrict access and follow the deployment's retention policy.

```
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-claims-1
```

## Document response journal

The documents mock records the claim number, response status, document count, and file names in the journal when it returns a document list. It does not log document contents. A successful empty list does not establish that a claim exists. Document names may themselves contain personal information; restrict journal access and follow the deployment's retention policy.

```
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-documents-1
```

## Policy response journal

The policies mock records the claim number, member number, response status, and an identifier for each candidate policy returned. The current policy table has no policy name field, so the journal uses a clearly labeled identifier built from the policy ID and vehicle details. These labels are not official policy names and do not confirm that a policy applies to the claim. The MCP server supplies the claim number with its policy request. Restrict access to the journal and follow the deployment's retention policy.

```
sudo journalctl -f CONTAINER_NAME=claimdesk-mcp-prototype-policies-1
```

## Test the running containers

The test runs inside the MCP container and uses synthetic test identities to create scoped assignments for golden claims 1 and 2. It checks cross-claim denial, uncredentialed requests, revocation, concurrent scopes, and read-only behavior. It does not call OpenAI or modify source data. It will create the configured mock journal entries for the test claims.

```
sudo docker compose exec -T boundary python /app/tests/scoping_smoke.py
```

## Required access restrictions

All three mocks are read-only and enforce the claim assigned to each operation. The [claim access requirements](CLAIM-ACCESS-REQUIREMENTS.md) describe the controls and their limitations. The scoped prototype endpoint is reviewer-only; the existing first-decision and review workflows are not yet migrated to it.

## Isolated mock failure tests

From `/home/ubuntu/capstone`, run:

```
./mcp-prototype/tests/run_mock_failure_tests.sh
```

The runner creates a temporary Docker project with synthetic claims and private test credentials. It checks a normal review; rejects a document belonging to another claim and a policy belonging to another member; and stops each of the claims, documents, policies and MCP containers in turn to verify that the reviewer endpoint returns an error without partial results. It also checks the relevant journal entries. The isolated containers are removed afterward. The runner requires Docker, passwordless `sudo`, and access to build the images. It does not stop the running application, change its database, run the first-decision model, or use OpenAI credits.

A policy for the same member but the wrong vehicle remains a candidate until a reviewer confirms the claim-to-policy link; this test checks the different-member ownership error rather than asserting that the mock can decide which candidate applies.

## Remaining work before cutover

Migrate the existing application workflows through the MCP server, preserving Cognito identity and role enforcement and keeping mock services read-only. Preserve claim-to-policy confirmation, exact source quotations, source versions and snapshots, police approval, human-only final decisions, the review queue, evaluation permissions, and durable decision history. Use least-privilege service and database credentials and prevent bypass through the network or database. Validate changes and race conditions across independently stored systems. The current JSON files are only a read-only prototype and are not synchronized mock databases.

The server uses the [official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk). MCP itself does not provide identity enforcement or network isolation.
