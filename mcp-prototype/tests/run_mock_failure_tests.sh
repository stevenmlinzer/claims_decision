#!/usr/bin/env bash
# Exercise failures in a disposable Docker project with synthetic data only.
set -euo pipefail
umask 077
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
project_dir=${CLAIMDESK_PROJECT_DIR:-$(cd "$script_dir/../.." && pwd)}
test_file=${FAULT_TEST_PY:-$script_dir/mock_failure_scenarios.py}
prototype=$project_dir/mcp-prototype
[[ -f "$prototype/compose.yaml" && -f "$test_file" ]] || { echo 'Project or failure tests not found.' >&2; exit 1; }
tmp=$(mktemp -d "${TMPDIR:-/tmp}/claimdesk-fault-tests.XXXXXXXX")
suffix=$(basename "$tmp" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9' | tail -c 9)
project=claimdesk-fault-$suffix
web_image=$project-web
mkdir -m 700 "$tmp/data" "$tmp/secrets"
for service in claims documents policies; do mkdir -m 700 "$tmp/data/$service"; done
cat > "$tmp/override.yaml" <<EOF
services:
  claims: {image: $project-claims}
  documents: {image: $project-documents}
  policies: {image: $project-policies}
  boundary: {image: $project-boundary}
EOF
compose() {
  sudo -n env SCOPING_SECRETS_DIR="$tmp/secrets" MOCK_DATA_DIR="$tmp/data" \
    docker compose -p "$project" -f "$prototype/compose.yaml" -f "$tmp/override.yaml" "$@"
}
cleanup() {
  status=$?
  trap - EXIT
  compose down --remove-orphans >/dev/null 2>&1 || { echo 'Could not remove the isolated test stack.' >&2; status=1; }
  sudo -n docker image rm "$web_image" "$project-claims" "$project-documents" "$project-policies" "$project-boundary" >/dev/null 2>&1 || true
  rm -rf -- "$tmp"
  exit "$status"
}
trap cleanup EXIT
python3 - "$tmp" <<'PY'
import json, secrets, sys
from pathlib import Path
root=Path(sys.argv[1])
for name in ('app','claims','documents','policies'):
    p=root/'secrets'/f'{name}.key'; p.write_text(secrets.token_hex(32)); p.chmod(0o600)
for cid, member_id in ((100,-10),(101,-11),(102,-12)):
    claim={'id':cid, 'claimant_first_name':f'Synthetic{cid}', 'claimant_last_name':'Example',
           'claimant_birthday':'1990-01-01'}
    member={'id':member_id, 'first_name':f'Synthetic{cid}', 'last_name':'Example', 'birthday':'1990-01-01'}
    records={
        'claims':{'claim':claim, 'matching_members':[member], 'evidence':[], 'damage':[]},
        'documents':[{'id':cid*10, 'claim_id':cid, 'file_name':f'claim-{cid}.txt', 'file_content':'SYNTHETIC'}],
        'policies':{str(member_id):[{'id':cid*100, 'mem_id':member_id,
                                    'car_year':2020, 'car_make':'Test', 'car_model':'Vehicle'}]},
    }
    if cid==101:
        records['documents']=[{'id':9990,'claim_id':999,'file_name':'OTHER_CLAIM_PRIVATE_DOCUMENT',
                               'file_content':'OTHER_CLAIM_PRIVATE_DOCUMENT'}]
    if cid==102:
        records['policies'][str(member_id)]=[{'id':99900,'mem_id':-99,'policy_name':'OTHER_MEMBER_PRIVATE_POLICY'}]
    for service,payload in records.items():
        p=root/'data'/service/f'{cid}.json'; p.write_text(json.dumps(payload)); p.chmod(0o600)
PY
printf 'Building isolated test containers...\n'
sudo -n docker build -t "$web_image" "$project_dir" >"$tmp/web-build.log" 2>&1 || { tail -30 "$tmp/web-build.log"; exit 1; }
compose up -d --build >"$tmp/compose-build.log" 2>&1 || { tail -30 "$tmp/compose-build.log"; exit 1; }
for attempt in $(seq 1 30); do
  if compose exec -T boundary python -c 'import socket; socket.create_connection(("127.0.0.1",8000),timeout=1).close()' >/dev/null 2>&1; then break; fi
  if [[ $attempt == 30 ]]; then echo 'The isolated boundary did not start.' >&2; exit 1; fi
  sleep 1
done
run_phase() {
  sudo -n docker run --rm --network "${project}_boundary_private" \
    -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/app -e MCP_BOUNDARY_URL=http://boundary:8000 \
    -e MCP_APP_KEY_FILE=/run/secrets/app.key -e FAULT_TEST_PHASE="$1" -e FAULT_TEST_DOWN="${2:-}" \
    -v "$tmp/secrets/app.key:/run/secrets/app.key:ro" -v "$test_file:/tmp/test_mock_failures.py:ro" \
    -w /app "$web_image" python /tmp/test_mock_failures.py
}
run_phase normal
compose logs --no-color documents >"$tmp/documents.log"
grep -Fq '"event":"mock.documents.response","service":"documents","status":403,"claim_id":101' "$tmp/documents.log" || { echo 'Wrong-document rejection was not recorded.' >&2; exit 1; }
compose logs --no-color policies >"$tmp/policies.log"
grep -Fq '"event":"mock.policies.response","service":"policies","status":403,"claim_id":102' "$tmp/policies.log" || { echo 'Wrong-policy rejection was not recorded.' >&2; exit 1; }
for service in claims documents policies boundary; do
  printf 'Interrupting isolated %s service...\n' "$service"
  compose stop --timeout 2 "$service" >/dev/null
  run_phase service_down "$service"
  if [[ "$service" != boundary ]]; then
    case "$service" in claims) tool=get_claim ;; documents) tool=list_documents ;; policies) tool=get_candidate_policies ;; esac
    compose logs --no-color boundary >"$tmp/boundary.log"
    grep -Fq "\"event\":\"mcp.tool.failed\",\"tool\":\"$tool\",\"claim_id\":100" "$tmp/boundary.log" || { echo "The $service failure was not recorded." >&2; exit 1; }
    grep -Fq '"event":"assignment.revoked","claim_id":100' "$tmp/boundary.log" || { echo 'The test assignment was not revoked.' >&2; exit 1; }
  fi
  compose start "$service" >/dev/null
  case "$service" in claims) port=8001 ;; documents) port=8002 ;; policies) port=8003 ;; boundary) port=8000 ;; esac
  for attempt in $(seq 1 30); do
    if compose exec -T "$service" python -c "import socket; socket.create_connection(('127.0.0.1',$port),timeout=1).close()" >/dev/null 2>&1; then break; fi
    if [[ $attempt == 30 ]]; then echo "The isolated $service did not restart." >&2; exit 1; fi
    sleep 1
  done
done
printf 'All isolated mock failure tests passed.\n'
