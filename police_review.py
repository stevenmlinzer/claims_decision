"""Police-investigation review helpers; no coverage or liability decisions."""
import hashlib
import json
import os
from datetime import date, datetime
from decimal import Decimal
from psycopg.types.json import Jsonb
from policy_link import current_confirmation, matching_members


def reviewer_group():
    return os.getenv('POLICE_REVIEWER_GROUP', 'police-investigation-reviewers').strip()


def can_review(session):
    user = session.get('user')
    if not isinstance(user, dict) or not user.get('sub'):
        return False
    groups = user.get('groups')
    return bool(reviewer_group()) and isinstance(groups, list) and reviewer_group() in groups


def evaluator_group():
    return os.getenv('EVALUATOR_GROUP', 'claim-evaluators').strip()


def can_evaluate(session):
    user = session.get('user')
    if not isinstance(user, dict) or not user.get('sub'):
        return False
    groups = user.get('groups')
    group = evaluator_group()
    # A configuration mistake must not collapse the evaluator and reviewer roles.
    return bool(group) and group != reviewer_group() and isinstance(groups, list) and group in groups


def is_police_report(evidence):
    return (evidence.get('evidence_type') or '').strip().lower().replace(' ', '_').replace('-', '_') == 'police_report'


def _default(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError(f'Unsupported evidence field: {type(value).__name__}')


def lock_claim_sources(conn, claim_id):
    """Lock claim-owned records while recording the review and its snapshot."""
    evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id=%s ORDER BY id FOR SHARE', (claim_id,)).fetchall()
    docs = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s ORDER BY id FOR SHARE', (claim_id,)).fetchall()
    link = conn.execute('SELECT policy_id,wording_version_id FROM claims.claim_policy_confirmation WHERE claim_id=%s ORDER BY id DESC LIMIT 1', (claim_id,)).fetchone()
    if link:
        claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
        matching_members(conn,claim,lock=True)
        conn.execute('SELECT id FROM claims.mem_policy WHERE id=%s FOR SHARE', (link['policy_id'],)).fetchone()
        conn.execute('SELECT id FROM claims.policy_wording_version WHERE id=%s FOR SHARE', (link['wording_version_id'],)).fetchone()
    return evidence, docs


def save_review_sources(conn, claim_id, scope, evidence, documents):
    """Store the available source records and actual document bytes transactionally."""
    serializable_evidence = json.loads(json.dumps(evidence, default=_default, ensure_ascii=False))
    policy_context = None
    if scope == 'claim':
        claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
        confirmation = current_confirmation(conn,claim)
        if confirmation:
            policy_context = {'status':confirmation['status'], 'confirmation_id':confirmation['link']['id'],
                              'reviewer':confirmation['link'].get('reviewer_email') or confirmation['link']['reviewer_sub'],
                              'reason':confirmation['link']['reason'], 'source_snapshot':confirmation['link']['source_snapshot']}
    snapshot = conn.execute('''INSERT INTO claims.review_source_snapshot (claim_id,scope,evidence,policy_context)
        VALUES (%s,%s,%s,%s) RETURNING id''', (claim_id,scope,Jsonb(serializable_evidence),Jsonb(policy_context) if policy_context else None)).fetchone()
    for doc in documents:
        content = bytes(doc['file_content'])
        conn.execute('''INSERT INTO claims.review_source_document
            (snapshot_id,claim_id,source_document_id,evidence_id,damage_id,document_type,file_name,content_type,description,file_content,content_sha256)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (snapshot['id'],claim_id,doc['id'],doc.get('evidence_id'),doc.get('damage_id'),doc['document_type'],doc['file_name'],doc['content_type'],doc.get('description'),content,hashlib.sha256(content).hexdigest()))
    return snapshot['id']


def report_fingerprint(evidence, documents):
    """Bind approval to the displayed evidence fields and linked document bytes."""
    keys = ('id', 'claim_id', 'evidence_type', 'evidence_description', 'evidence_conditions',
            'evd_full_name', 'evd_relation', 'evd_incident_datetime', 'evd_gather_date')
    body = {'evidence': {key: evidence.get(key) for key in keys}, 'documents': []}
    for doc in sorted(documents, key=lambda d: d['id']):
        body['documents'].append({'id': doc['id'], 'document_type': doc.get('document_type'),
                                  'file_name': doc.get('file_name'), 'content_type': doc.get('content_type'),
                                  'content_sha256': hashlib.sha256(bytes(doc['file_content'])).hexdigest()})
    encoded = json.dumps(body, default=_default, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def review_status(latest, fingerprint):
    if not latest:
        return 'pending'
    if latest['action'] == 'withdrawn':
        return 'withdrawn'
    if latest['evidence_fingerprint'] != fingerprint:
        return 'changed'
    return 'approved'


def claim_police_status(conn, claim_id):
    """Return current review status and source version for every report on a claim."""
    evidence = conn.execute("""SELECT * FROM claims.claim_evidence WHERE claim_id=%s
        AND regexp_replace(lower(trim(evidence_type)), '[ -]+', '_', 'g')='police_report' ORDER BY id""", (claim_id,)).fetchall()
    docs = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall()
    latest = conn.execute('''SELECT DISTINCT ON (evidence_id) id, evidence_id, action, evidence_fingerprint
        FROM claims.police_investigation_review WHERE claim_id=%s ORDER BY evidence_id, id DESC''', (claim_id,)).fetchall()
    by_id = {row['evidence_id']: row for row in latest}
    result = []
    for item in evidence:
        fingerprint = report_fingerprint(item, [doc for doc in docs if doc['evidence_id'] == item['id']])
        review = by_id.get(item['id'])
        result.append({'evidence_id': item['id'], 'status': review_status(review, fingerprint),
                       'fingerprint': fingerprint, 'review_id': review['id'] if review else None})
    police_ids = {item['id'] for item in evidence}
    for doc in docs:
        kind = (doc.get('document_type') or '').strip().lower().replace(' ', '_').replace('-', '_')
        if kind == 'police_report' and doc.get('evidence_id') not in police_ids:
            result.append({'document_id': doc['id'], 'status': 'needs_link',
                           'fingerprint': hashlib.sha256(bytes(doc['file_content'])).hexdigest(), 'review_id': None})
    return result


def claim_source_fingerprint(conn, claim_id):
    """Fingerprint the claim and available source records without persisting their contents."""
    claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
    members = conn.execute('''SELECT * FROM claims.member WHERE lower(trim(first_name))=lower(trim(%s))
        AND lower(trim(last_name))=lower(trim(%s)) AND birthday=%s ORDER BY id''',
        (claim['claimant_first_name'],claim['claimant_last_name'],claim['claimant_birthday'])).fetchall()
    policies = conn.execute('SELECT * FROM claims.mem_policy WHERE mem_id=ANY(%s) ORDER BY id',
                            ([row['id'] for row in members],)).fetchall() if members else []
    damages = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall()
    evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall()
    raw_docs = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall()
    documents = []
    for row in raw_docs:
        doc = dict(row)
        doc['file_content'] = hashlib.sha256(bytes(doc['file_content'])).hexdigest()
        documents.append(doc)
    body = {'claim': claim, 'members': members, 'policies': policies, 'damages': damages, 'evidence': evidence, 'documents': documents}
    confirmation = current_confirmation(conn,claim)
    if confirmation:
        body['policy_confirmation'] = {'id':confirmation['link']['id'], 'status':confirmation['status'],
                                       'source_fingerprint':confirmation['link']['source_fingerprint']}
    encoded = json.dumps(body, default=_default, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def claim_review_fingerprint(assessment_id, reports, source_fingerprint):
    content = json.dumps({'assessment_id': assessment_id, 'reports': reports, 'sources': source_fingerprint}, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(content).hexdigest()
