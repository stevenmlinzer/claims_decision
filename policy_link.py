"""Candidate vehicle policies and reviewer-confirmed policy wording links."""
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from psycopg.types.json import Jsonb


class PolicyLinkError(Exception):
    pass


def _serialize(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError(f'Unsupported value: {type(value).__name__}')


def _normal(value):
    return ' '.join((value or '').split()).casefold()


def matches_vehicle(policy, make, model, year):
    return bool(_normal(make) and _normal(model) and year and
                _normal(policy.get('car_make')) == _normal(make) and
                _normal(policy.get('car_model')) == _normal(model) and
                policy.get('car_year') == year)


def identity_matches(claim, member):
    return bool(claim.get('claimant_birthday') and
                claim['claimant_birthday'] == member.get('birthday') and
                _normal(claim.get('claimant_first_name')) and
                _normal(claim.get('claimant_last_name')) and
                _normal(claim.get('claimant_first_name')) == _normal(member.get('first_name')) and
                _normal(claim.get('claimant_last_name')) == _normal(member.get('last_name')))


def confirmation_snapshot(claim, member, policy, wording, make, model, year):
    # Freeze all fields affecting eligibility, coverage and source wording.
    return {'claim': {k: claim.get(k) for k in ('id','claimant_first_name','claimant_last_name','claimant_birthday','incident_datetime')},
            'member': {k: member.get(k) for k in ('id','first_name','last_name','birthday')},
            'policy': dict(policy), 'wording': dict(wording),
            'vehicle': {'make':make, 'model':model, 'year':year}}


def snapshot_digest(snapshot):
    serialized = json.dumps(snapshot, default=_serialize, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(serialized).hexdigest()


def matching_members(conn, claim, lock=False):
    return conn.execute('''SELECT * FROM claims.member WHERE lower(trim(first_name))=lower(trim(%s))
        AND lower(trim(last_name))=lower(trim(%s)) AND birthday=%s ORDER BY id''' + (' FOR SHARE' if lock else ''),
        (claim.get('claimant_first_name'),claim.get('claimant_last_name'),claim.get('claimant_birthday'))).fetchall()


def is_golden_claim(conn, claim_id):
    if not conn.execute("SELECT to_regclass('test_fixtures.golden_claims') AS name").fetchone()['name']:
        return False
    return bool(conn.execute('SELECT 1 FROM test_fixtures.golden_claims WHERE claim_id=%s', (claim_id,)).fetchone())


def confirm_policy(conn, claim_id, policy_id, wording_id, make, model, year, reason, actor):
    """Record a reviewed link only when identity, vehicle and source scope match."""
    if not all((_normal(make), _normal(model), year, reason.strip(), actor.get('sub'))):
        raise PolicyLinkError('Vehicle, source reason, and reviewer identity are required.')
    claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
    if not claim:
        raise LookupError('Claim not found.')
    members = matching_members(conn, claim, lock=True)
    if len(members) != 1 or not identity_matches(claim,members[0]):
        raise PolicyLinkError('A unique claimant-to-member match is required before confirming a policy.')
    policy = conn.execute('SELECT * FROM claims.mem_policy WHERE id=%s FOR SHARE', (policy_id,)).fetchone()
    wording = conn.execute('SELECT * FROM claims.policy_wording_version WHERE id=%s FOR SHARE', (wording_id,)).fetchone()
    if not policy or policy['mem_id'] != members[0]['id'] or not matches_vehicle(policy,make,model,year):
        raise PolicyLinkError('The policy must belong to the matched member and match the identified vehicle.')
    if not wording:
        raise PolicyLinkError('The selected policy wording version was not found.')
    if wording['is_test'] and not is_golden_claim(conn,claim_id):
        raise PolicyLinkError('Test-only wording may be used only for golden-set claims.')
    incident = claim.get('incident_datetime')
    if not incident or not wording['effective_from'] <= incident.date() <= wording['effective_to']:
        raise PolicyLinkError('The incident date must fall within the supplied wording-version dates.')
    snapshot = confirmation_snapshot(claim,members[0],policy,wording,make,model,year)
    saved = json.loads(json.dumps(snapshot,default=_serialize,ensure_ascii=False))
    row = conn.execute('''INSERT INTO claims.claim_policy_confirmation
        (claim_id,policy_id,wording_version_id,vehicle_make,vehicle_model,vehicle_year,reason,source_fingerprint,source_snapshot,reviewer_sub,reviewer_email)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,confirmed_at''',
        (claim_id,policy_id,wording_id,make.strip(),model.strip(),year,reason.strip(),snapshot_digest(snapshot),Jsonb(saved),actor['sub'],actor.get('email'))).fetchone()
    return row


def current_confirmation(conn, claim):
    link = conn.execute('SELECT * FROM claims.claim_policy_confirmation WHERE claim_id=%s ORDER BY id DESC LIMIT 1', (claim['id'],)).fetchone()
    if not link:
        return None
    if conn.execute('SELECT 1 FROM claims.claim_policy_revocation WHERE confirmation_id=%s', (link['id'],)).fetchone():
        return {'status':'revoked', 'link':link}
    policy = conn.execute('SELECT * FROM claims.mem_policy WHERE id=%s', (link['policy_id'],)).fetchone()
    wording = conn.execute('SELECT * FROM claims.policy_wording_version WHERE id=%s', (link['wording_version_id'],)).fetchone()
    members = matching_members(conn, claim)
    if not policy or not wording or len(members) != 1 or policy['mem_id'] != members[0]['id']:
        return {'status':'stale', 'link':link}
    if wording['is_test'] and not is_golden_claim(conn,claim['id']):
        return {'status':'stale', 'link':link}
    current = confirmation_snapshot(claim,members[0],policy,wording,link['vehicle_make'],link['vehicle_model'],link['vehicle_year'])
    if not identity_matches(claim,members[0]) or not matches_vehicle(policy,link['vehicle_make'],link['vehicle_model'],link['vehicle_year']) or snapshot_digest(current) != link['source_fingerprint']:
        return {'status':'stale', 'link':link}
    return {'status':'confirmed', 'link':link, 'policy':policy, 'wording':wording}
