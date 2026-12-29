#!/usr/bin/env bash
# Disposable databases and fixture model only; never connects to live claims.
set -euo pipefail
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
test_image=${CLAIMDESK_TEST_IMAGE:-claimdesk-four-agent-test}
network=claim-four-agent-test-net
container=claim-four-agent-test-db
if sudo -n docker inspect "$container" >/dev/null 2>&1 || sudo -n docker network inspect "$network" >/dev/null 2>&1; then
  echo 'Reserved isolated test resources already exist; stopping.' >&2
  exit 1
fi
sudo -n docker network create "$network" >/dev/null
cleanup() {
  sudo -n docker rm -f "$container" >/dev/null 2>&1 || true
  sudo -n docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT
sudo -n docker run -d --rm --name "$container" --network "$network" --network-alias claim-review-test-db \
  -e POSTGRES_PASSWORD=fixture-test -v "$repo_dir/db/init:/fixture-init:ro" -v "$repo_dir/db/seed:/seed:ro" postgres:17 >/dev/null
for attempt in $(seq 1 40); do
  if sudo -n docker exec "$container" pg_isready -U postgres >/dev/null 2>&1; then break; fi
  if [[ $attempt == 40 ]]; then echo 'Isolated database did not start.' >&2; exit 1; fi
  sleep 1
done
for db in agents policy police; do
  sudo -n docker exec "$container" createdb -U postgres "$db"
  for file in /fixture-init/01-schema.sql /fixture-init/02-sample-data.sql /fixture-init/03-claim-member-match.sql /fixture-init/04-claim-documents.sql /fixture-init/05-claim-assessment.sql /fixture-init/06-assessment-vehicle.sql /fixture-init/07-police-investigation-review.sql /fixture-init/08-claim-final-decision.sql /fixture-init/09-final-decision-reason.sql /fixture-init/10-claim-review-queue.sql /fixture-init/11-review-source-snapshots.sql /fixture-init/12-policy-wording.sql /seed/golden-claims.sql /seed/golden-police-preference.sql /seed/test-policy-wording.sql; do
    sudo -n docker exec "$container" psql -q -U postgres -d "$db" -v ON_ERROR_STOP=1 -f "$file" >/dev/null
  done
done
run_test() {
  db=$1; file=$2; guard=$3
  sudo -n docker run --rm --network "$network" -e PYTHONPATH=/app:/tests -e PGHOST=claim-review-test-db \
    -e PGUSER=postgres -e PGDATABASE="$db" -e PGPASSWORD=fixture-test -e "$guard=true" \
    -e AUTH_SESSION_SECRET=fixture-secret-of-at-least-32-characters -e COGNITO_CLIENT_ID=fixture \
    -e COGNITO_CLIENT_SECRET=fixture -e COGNITO_ISSUER=https://example.test -e COGNITO_DOMAIN=https://example.test \
    -e OPENAI_API_KEY=fixture -e OPENAI_MODEL=fixture -v "$repo_dir/tests:/tests:ro" \
    "$test_image" python "/tests/$file"
}
run_test agents test_four_agent_integration.py ALLOW_ISOLATED_AGENT_TEST
run_test policy test_policy_link_integration.py ALLOW_ISOLATED_POLICY_TEST
run_test police test_police_review_integration.py ALLOW_ISOLATED_REVIEW_TEST
