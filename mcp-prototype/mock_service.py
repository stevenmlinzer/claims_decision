"""Read-only development mocks backed by isolated JSON exports.

Development mocks validate single-use claim-scoped grants against the MCP boundary.
Run only on the isolated Docker networks in compose.yaml.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SERVICE = os.environ['MOCK_SERVICE']
if SERVICE not in {'claims', 'documents', 'policies'}:
    raise RuntimeError('Unknown mock service')
DATA_DIR = Path(os.environ['MOCK_DATA_DIR'])


def claim_file(claim_id):
    # Claim numbers are parsed as integers before this function is called.
    if type(claim_id) is not int or claim_id <= 0:
        return None
    path = DATA_DIR / f'{claim_id}.json'
    try:
        with path.open(encoding='utf-8') as source:
            return json.load(source)
    except FileNotFoundError:
        return None


def service_key():
    path = os.environ.get('SERVICE_KEY_FILE', '')
    if not path:
        raise RuntimeError('SERVICE_KEY_FILE is required')
    value = Path(path).read_text(encoding='utf-8').strip()
    if len(value) < 40:
        raise RuntimeError('Service key must be sufficiently long')
    return value


def authorize_read(authorization, claim_id, member_id=None):
    if not authorization.startswith('Bearer ') or len(authorization) > 128:
        return False
    grant = authorization[7:]
    payload = json.dumps({'grant': grant, 'claim_id': claim_id, 'member_id': member_id}).encode()
    request = Request(os.environ['GATEWAY_VERIFY_URL'], data=payload, method='POST', headers={
        'Content-Type': 'application/json', 'X-Claimdesk-Service': SERVICE,
        'X-Claimdesk-Service-Key': service_key()})
    try:
        with urlopen(request, timeout=5) as response:
            return response.status == 200 and json.load(response).get('authorized') is True
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        return False


def member_matches_claim(member, claim):
    def normalized(value):
        return value.strip().lower() if isinstance(value, str) else ''
    first = normalized(claim.get('claimant_first_name'))
    last = normalized(claim.get('claimant_last_name'))
    birthday = claim.get('claimant_birthday')
    return bool(first and last and birthday and normalized(member.get('first_name')) == first
                and normalized(member.get('last_name')) == last and member.get('birthday') == birthday)


def policy_log_label(policy):
    """Use a real name when supplied, otherwise identify the vehicle policy."""
    name = policy.get('policy_name')
    if isinstance(name, str) and name.strip():
        return {'policy_id': policy.get('id'), 'policy_label': name, 'label_source': 'policy_name'}
    vehicle = ' '.join(str(value).strip() for value in
                       (policy.get('car_year'), policy.get('car_make'), policy.get('car_model'))
                       if value is not None and str(value).strip())
    label = f"Policy #{policy.get('id')}" + (f" ({vehicle})" if vehicle else '')
    return {'policy_id': policy.get('id'), 'policy_label': label, 'label_source': 'vehicle_and_id'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # The default log includes the raw URL, so emit only safe metadata below.
        pass

    def send_response(self, code, message=None):
        try:
            request_event = getattr(self, '_request_event', None)
            entry = {'event': 'mock.request', 'service': SERVICE, 'status': code}
            if request_event is not None:
                entry.update(request_event)
            print(json.dumps(entry, separators=(',', ':'), ensure_ascii=True), flush=True)
        except (OSError, TypeError, ValueError):
            pass
        return super().send_response(code, message)

    def do_GET(self):
        self._request_event = None
        parts = urlsplit(self.path).path.strip('/').split('/')
        result = None
        try:
            if SERVICE == 'claims' and len(parts) == 2 and parts[0] == 'claims':
                claim_id = int(parts[1])
                self._request_event = {'event': 'mock.claim.request', 'claim_id': claim_id}
                if not authorize_read(self.headers.get('Authorization', ''), claim_id):
                    self.send_response(403); self.end_headers(); return
                result = claim_file(claim_id)
                if result is not None:
                    claim = result.get('claim') or {}
                    if claim.get('id') != claim_id or any(
                        item.get('claim_id') != claim_id for name in ('evidence', 'damage') for item in result.get(name, [])
                    ) or any(not member_matches_claim(member, claim) for member in result.get('matching_members', [])):
                        self.send_response(403); self.end_headers(); return
                    for field in ('claimant_first_name', 'claimant_last_name',
                                  'plaintiff_first_name', 'plaintiff_last_name',
                                  'incident_datetime', 'incident_city', 'incident_state'):
                        self._request_event[field] = claim.get(field)
            elif SERVICE == 'documents' and len(parts) == 3 and parts[0] == 'claims' and parts[2] == 'documents':
                claim_id = int(parts[1])
                self._request_event = {'event': 'mock.documents.response', 'claim_id': claim_id}
                if not authorize_read(self.headers.get('Authorization', ''), claim_id):
                    self.send_response(403); self.end_headers(); return
                result = claim_file(claim_id)
                if result is None:
                    self.send_response(404); self.end_headers(); return
                if not isinstance(result, list) or any(doc.get('claim_id') != claim_id for doc in result):
                    self.send_response(403); self.end_headers(); return
                self._request_event.update(document_count=len(result),
                                           document_names=[doc.get('file_name') for doc in result])
            elif SERVICE == 'policies' and len(parts) == 4 and parts[0] == 'claims' and parts[2] == 'members':
                claim_id, member_id = int(parts[1]), int(parts[3])
                self._request_event = {'event': 'mock.policies.response', 'claim_id': claim_id}
                if not authorize_read(self.headers.get('Authorization', ''), claim_id, member_id):
                    self.send_response(403); self.end_headers(); return
                claim_policies = claim_file(claim_id)
                if not isinstance(claim_policies, dict) or str(member_id) not in claim_policies:
                    self.send_response(403); self.end_headers(); return
                result = claim_policies[str(member_id)]
                if not isinstance(result, list) or any(policy.get('mem_id') != member_id for policy in result):
                    self.send_response(403); self.end_headers(); return
                self._request_event.update(member_id=member_id, policy_count=len(result),
                                           policies=[policy_log_label(policy) for policy in result])
        except ValueError:
            pass
        if result is None:
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(result, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    service_key()  # Fail closed if the private service credential is unavailable.
    if not DATA_DIR.is_dir():
        raise RuntimeError('Claim data directory is unavailable')
    server = ThreadingHTTPServer((os.environ.get('MOCK_BIND_HOST', '127.0.0.1'), int(os.environ['MOCK_PORT'])), Handler)
    print(json.dumps({'event': 'mock.started', 'service': SERVICE}, separators=(',', ':')), flush=True)
    server.serve_forever()
