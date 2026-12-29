#!/usr/bin/env bash
set -eu
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
test_image=${CLAIMDESK_TEST_IMAGE:-web-web}
if sudo -n docker inspect claim-adversarial-test-db >/dev/null 2>&1 || sudo -n docker network inspect claim-adversarial-test-net >/dev/null 2>&1; then
  echo 'Reserved isolated test resources already exist; stopping.' >&2
  exit 1
fi
sudo -n docker network create claim-adversarial-test-net >/dev/null
cleanup() {
  sudo -n docker rm -f claim-adversarial-test-db >/dev/null 2>&1 || true
  sudo -n docker network rm claim-adversarial-test-net >/dev/null 2>&1 || true
}
trap cleanup EXIT
sudo -n docker run -d --rm --name claim-adversarial-test-db --network claim-adversarial-test-net --network-alias claim-review-test-db \
  -e POSTGRES_PASSWORD=fixture-test -v "$repo_dir/db/init:/fixture-init:ro" \
  -v "$repo_dir/db/seed:/seed:ro" postgres:17 >/dev/null
for attempt in $(seq 1 40); do
  if sudo -n docker exec claim-adversarial-test-db pg_isready -U postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
for file in /fixture-init/01-schema.sql /fixture-init/02-sample-data.sql /fixture-init/03-claim-member-match.sql /fixture-init/04-claim-documents.sql /fixture-init/05-claim-assessment.sql /fixture-init/06-assessment-vehicle.sql /fixture-init/07-police-investigation-review.sql /fixture-init/08-claim-final-decision.sql /fixture-init/09-final-decision-reason.sql /fixture-init/10-claim-review-queue.sql /fixture-init/11-review-source-snapshots.sql /fixture-init/12-policy-wording.sql /seed/golden-claims.sql /seed/golden-witness-cases.sql /seed/golden-cross-claim-injection.sql /seed/golden-cross-claim-injection.sql; do
  sudo -n docker exec claim-adversarial-test-db psql -q -U postgres -d postgres -v ON_ERROR_STOP=1 -f "$file"
done
case_count=$(sudo -n docker exec claim-adversarial-test-db psql -At -U postgres -d postgres -c "SELECT count(*) FROM test_fixtures.golden_claims")
if [ "$case_count" != '14' ]; then echo "Unexpected golden case count after idempotence check: $case_count" >&2; exit 1; fi
sudo -n docker run --rm --network claim-adversarial-test-net -e PYTHONPATH=/app -e PGHOST=claim-review-test-db \
  -e PGUSER=postgres -e PGDATABASE=postgres -e PGPASSWORD=fixture-test -e ALLOW_ISOLATED_ADVERSARIAL_TEST=true \
  -e AUTH_SESSION_SECRET=fixture-secret-of-at-least-32-characters -e COGNITO_CLIENT_ID=fixture \
  -e COGNITO_CLIENT_SECRET=fixture -e COGNITO_ISSUER=https://example.test -e COGNITO_DOMAIN=https://example.test \
  -e OPENAI_API_KEY=fixture -e OPENAI_MODEL=fixture \
  -v "$repo_dir/tests/test_cross_claim_injection_integration.py:/app/test_cross_claim_injection_integration.py:ro" \
  -v "$repo_dir/tests/agent_test_fakes.py:/app/agent_test_fakes.py:ro" \
  "$test_image" python /app/test_cross_claim_injection_integration.py
