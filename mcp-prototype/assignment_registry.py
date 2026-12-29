"""In-memory, short-lived operation scopes and single-use mock read grants."""
from dataclasses import dataclass
import secrets
import threading
import time

MAX_ASSIGNMENT_SECONDS = 120
MAX_GRANT_SECONDS = 10
MAX_ASSIGNMENTS = 1000


@dataclass(frozen=True)
class Assignment:
    token: str
    claim_id: int
    subject: str
    expires_at: int


class Registry:
    def __init__(self):
        self._assignments = {}
        self._grants = {}
        self._lock = threading.Lock()

    def _clean(self, now):
        self._assignments = {key: value for key, value in self._assignments.items() if value.expires_at > now}
        self._grants = {key: value for key, value in self._grants.items()
                        if value['expires_at'] > now and value['assignment'] in self._assignments}

    def create(self, claim_id, subject, user_expires_at):
        now = int(time.time())
        if type(claim_id) is not int or claim_id <= 0 or not isinstance(subject, str) or not subject.strip() or len(subject) > 256:
            raise ValueError('Invalid assignment')
        if type(user_expires_at) is not int or user_expires_at <= now:
            raise ValueError('Expired user session')
        with self._lock:
            self._clean(now)
            if len(self._assignments) >= MAX_ASSIGNMENTS:
                raise RuntimeError('Assignment capacity reached')
            token = secrets.token_urlsafe(32)
            assignment = Assignment(token, claim_id, subject, min(user_expires_at, now + MAX_ASSIGNMENT_SECONDS))
            self._assignments[token] = assignment
            return assignment

    def get(self, token):
        if not isinstance(token, str) or len(token) > 100:
            return None
        with self._lock:
            now = int(time.time())
            self._clean(now)
            return self._assignments.get(token)

    def revoke(self, token):
        if not isinstance(token, str) or len(token) > 100:
            return
        with self._lock:
            self._assignments.pop(token, None)
            self._clean(int(time.time()))

    def grant(self, assignment_token, service, claim_id, member_id=None):
        with self._lock:
            now = int(time.time())
            self._clean(now)
            assignment = self._assignments.get(assignment_token)
            if not assignment or type(claim_id) is not int or claim_id != assignment.claim_id:
                raise PermissionError('Claim scope denied')
            if service not in ('claims', 'documents', 'policies'):
                raise PermissionError('Service denied')
            if (service == 'policies' and type(member_id) is not int) or (service != 'policies' and member_id is not None):
                raise PermissionError('Member scope denied')
            token = secrets.token_urlsafe(32)
            self._grants[token] = {'assignment': assignment_token, 'service': service,
                                   'claim_id': claim_id, 'member_id': member_id,
                                   'expires_at': min(assignment.expires_at, now + MAX_GRANT_SECONDS)}
            return token

    def consume(self, token, service, claim_id, member_id=None):
        if not isinstance(token, str) or len(token) > 100:
            return False
        with self._lock:
            now = int(time.time())
            self._clean(now)
            grant = self._grants.pop(token, None)
            if not grant or grant['service'] != service or grant['claim_id'] != claim_id or grant['member_id'] != member_id:
                return False
            assignment = self._assignments.get(grant['assignment'])
            return bool(assignment and assignment.claim_id == claim_id)
