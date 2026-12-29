import logging
import os
import hmac
from datetime import date

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi import HTTPException, Query, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

from police_review import (can_review, can_evaluate, is_police_report, report_fingerprint, review_status,
                           claim_police_status, claim_review_fingerprint, claim_source_fingerprint,
                           lock_claim_sources, save_review_sources)
from psycopg.types.json import Jsonb
from review_insights import summarize_decisions
from first_decision import check_saved_findings, check_saved_agents, assessment_sources
from policy_link import current_confirmation, is_golden_claim, confirm_policy, PolicyLinkError
from phrase_analysis import analyze_phrase, claim_source_text
from first_decision import AssessmentError
from activity_log import emit, workflow

import psycopg
from psycopg.rows import dict_row

templates = Jinja2Templates(directory="templates")
logger = logging.getLogger(__name__)

app = FastAPI(title="Auto Claims Website")

from auth import configure_auth
configure_auth(app)


@app.on_event('startup')
def log_service_startup():
    emit('service.started', service='web')


@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <!doctype html>
    <html lang="en">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>First Claims Website</title>
      <style>
        body {
          margin: 0;
          background: #101827;
          color: #edf2fa;
          font-family: system-ui, sans-serif;
        }
        main { max-width: 720px; margin: 12vh auto; padding: 24px; }
        h1 { font-size: clamp(2rem, 6vw, 4rem); }
        p { line-height: 1.7; color: #b8c8df; }
        a { color: #7dd3fc; }
      </style>
    </head>
    <body>
      <main>
        <p>DEVELOPMENT ENVIRONMENT</p>
        <h1>Claims First Decision Powered by AI</h1>
        <p>FastAPI is running inside Docker on AWS.
           This is the starting point for your LLM and AI-agent application.</p>
        <form method="post" action="/auth/logout"><button type="submit">Sign out</button></form>
        <p><a href="/claims">View Claims Backlog</a></p>
        <p><a href="/members">View Members and Policies →</a></p>
        <a href="/docs">Explore the API →</a>
      </main>
    </body>
    </html>
    """


@app.get("/members", response_class=HTMLResponse)
def members_page(
    request: Request,
    page: int = Query(default=1, ge=1),
):
    page_size = 25

    try:
        # Psycopg reads the PG* environment variables from Compose.
        with psycopg.connect(
            connect_timeout=5,
            row_factory=dict_row,
            options="-c default_transaction_read_only=on",
        ) as conn:
            members = conn.execute(
                """
                SELECT id, first_name, last_name, address, city, state, zip
                FROM claims.member
                ORDER BY id
                LIMIT %s OFFSET %s
                """,
                (page_size + 1, (page - 1) * page_size),
            ).fetchall()

            has_next = len(members) > page_size
            members = members[:page_size]

            policies_by_member = {}
            if members:
                policies = conn.execute(
                    """
                    SELECT *
                    FROM claims.mem_policy
                    WHERE mem_id = ANY(%s)
                    ORDER BY mem_id, id
                    """,
                    ([member["id"] for member in members],),
                ).fetchall()

                for policy in policies:
                    policies_by_member.setdefault(
                        policy["mem_id"], []
                    ).append(policy)

    except psycopg.Error:
        logger.exception("Unable to load members and policies")
        raise HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        ) from None

    return templates.TemplateResponse(
        request=request,
        name="members.html",
        context={
            "members": members,
            "policies_by_member": policies_by_member,
            "page": page,
            "has_next": has_next,
        },
    )


@app.get('/claims', response_class=HTMLResponse)
def claims_page(request: Request, q: str = Query(default='', max_length=100),
                claim_id: int | None = Query(default=None, ge=1),
                page: int = Query(default=1, ge=1),
                status: Literal['all', 'information_needed', 'ready_for_review', 'decided'] = 'all'):
    """Read-only claims worklist. No coverage decision is made here."""
    page_size = 25
    search = q.strip()
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                             options='-c default_transaction_read_only=on') as conn:
            # Escape wildcard characters so a search is interpreted literally.
            pattern = '%' + search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            where = """WHERE (%s = '' OR CAST(c.id AS text) ILIKE %s
                       OR c.claimant_first_name ILIKE %s OR c.claimant_last_name ILIKE %s
                       OR (c.claimant_first_name || ' ' || c.claimant_last_name) ILIKE %s)"""
            queue_join = ''' LEFT JOIN LATERAL (SELECT event_type FROM claims.claim_review_queue_event e
                WHERE e.claim_id=c.id ORDER BY e.id DESC LIMIT 1) qevent ON true
                LEFT JOIN LATERAL (SELECT id FROM claims.claim_final_decision d
                WHERE d.claim_id=c.id ORDER BY d.id DESC LIMIT 1) final ON true '''
            state_expr = """CASE WHEN qevent.event_type='information_needed' THEN 'information_needed'
                WHEN qevent.event_type='ready_for_review' THEN 'ready_for_review'
                WHEN qevent.event_type='decision_recorded' OR final.id IS NOT NULL THEN 'decided'
                ELSE 'ready_for_review' END"""
            where += ' AND (%s = \'all\' OR (' + state_expr + ') = %s)'
            params = (search, pattern, pattern, pattern, pattern, status, status)
            total = conn.execute('SELECT count(*) AS n FROM claims.claim c ' + queue_join + where, params).fetchone()['n']
            assessment_join = ''' LEFT JOIN LATERAL (SELECT certainty_score,
                information_considered->>'assessment_version' AS assessment_version
                FROM claims.claim_assessment a WHERE a.claim_id=c.id
                ORDER BY a.assessed_at DESC, a.id DESC LIMIT 1) latest_assessment ON true '''
            rows = conn.execute('''SELECT c.id, c.claimant_first_name, c.claimant_last_name,
                c.incident_datetime, c.incident_city, c.incident_state, c.total_claim_amt,
                latest_assessment.certainty_score AS latest_confidence,
                latest_assessment.assessment_version AS latest_assessment_version, ''' + state_expr + ''' AS queue_status
                FROM claims.claim c ''' + queue_join + assessment_join + where + ''' ORDER BY c.incident_datetime DESC NULLS LAST, c.id DESC
                LIMIT %s OFFSET %s''', (*params, page_size, (page - 1) * page_size)).fetchall()
            selected = None
            matches, policies, damage, evidence, documents = [], [], [], [], []
            final_review = None
            queue = None
            policy_confirmation = None
            policy_wording_versions = []
            policy_confirmation_history = []
            corporate_versions = []
            selected_is_golden = False
            if claim_id is None and rows:
                claim_id = rows[0]['id']
            if claim_id is not None:
                selected = conn.execute('SELECT * FROM claims.claim WHERE id = %s', (claim_id,)).fetchone()
                if selected:
                    matches = conn.execute('''SELECT id, first_name, last_name FROM claims.member
                        WHERE lower(trim(first_name)) = lower(trim(%s))
                          AND lower(trim(last_name)) = lower(trim(%s)) AND birthday = %s
                        ORDER BY id LIMIT 2''', (selected['claimant_first_name'], selected['claimant_last_name'], selected['claimant_birthday'])).fetchall()
                    if len(matches) == 1:
                        policies = conn.execute('''SELECT id, start_date, end_date, car_year, car_make, car_model,
                            collision_deductable_amt, comprehensive_deductable_amt, liab_body_amt, liab_prop_amt
                            FROM claims.mem_policy WHERE mem_id = %s ORDER BY id''', (matches[0]['id'],)).fetchall()
                    selected_is_golden = is_golden_claim(conn,selected['id'])
                    policy_confirmation = current_confirmation(conn, selected)
                    policy_confirmation_history = conn.execute('''SELECT c.id,c.policy_id,c.wording_version_id,c.reason,c.reviewer_sub,c.reviewer_email,c.confirmed_at,
                        r.reason AS withdrawn_reason,r.reviewer_email AS withdrawn_by,r.revoked_at
                        FROM claims.claim_policy_confirmation c LEFT JOIN claims.claim_policy_revocation r ON r.confirmation_id=c.id
                        WHERE c.claim_id=%s ORDER BY c.id DESC LIMIT 20''',(claim_id,)).fetchall()
                    if selected.get('incident_datetime'):
                        policy_wording_versions = conn.execute('''SELECT id, version_label, title, effective_from, effective_to, is_test
                            FROM claims.policy_wording_version WHERE effective_from<=%s AND effective_to>=%s
                            AND (NOT is_test OR %s) ORDER BY id''',
                            (selected['incident_datetime'].date(),selected['incident_datetime'].date(),selected_is_golden)).fetchall()
                    incident_day = selected['incident_datetime'].date() if selected.get('incident_datetime') else None
                    corporate_versions = conn.execute('''SELECT id,document_name,version_label,is_test FROM claims.corporate_document_version
                        WHERE (NOT is_test OR %s) AND ((effective_from IS NULL AND effective_to IS NULL) OR
                        (%s::date IS NOT NULL AND (effective_from IS NULL OR effective_from<=%s) AND (effective_to IS NULL OR effective_to>=%s))) ORDER BY document_name,version_label''',
                        (selected_is_golden,incident_day,incident_day,incident_day)).fetchall()
                    damage = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    documents = conn.execute('SELECT id, document_type, file_name, content_type, evidence_id, damage_id FROM claims.claim_document WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    assessment = conn.execute('''SELECT id, recommendation, certainty_score, explanation, information_considered, missing_information, assessed_at
                        FROM claims.claim_assessment WHERE claim_id=%s ORDER BY assessed_at DESC, id DESC LIMIT 1''', (claim_id,)).fetchone()
                    reports = claim_police_status(conn, claim_id)
                    final_history = conn.execute('''SELECT id, assessment_id, decision, reviewer_sub, reviewer_email,
                        note, review_fingerprint, source_snapshot_id, decided_at FROM claims.claim_final_decision
                        WHERE claim_id=%s ORDER BY id DESC LIMIT 20''', (claim_id,)).fetchall()
                    queue_history = conn.execute('''SELECT id,event_type,reason,reviewer_sub,reviewer_email,source_snapshot_id,recorded_at
                        FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 20''', (claim_id,)).fetchall()
                    latest_queue_event = queue_history[0] if queue_history else None
                    queue_status = latest_queue_event['event_type'] if latest_queue_event else ('decision_recorded' if final_history else 'ready_for_review')
                    queue = {'status': queue_status, 'history': queue_history,
                             'latest_event_id': latest_queue_event['id'] if latest_queue_event else None,
                             'can_review': can_review(request.session)}
                    source_fingerprint = claim_source_fingerprint(conn, claim_id) if assessment else None
                    fingerprint = claim_review_fingerprint(assessment['id'], reports, source_fingerprint) if assessment else None
                    info = (assessment['information_considered'] or {}) if assessment else {}
                    current_version = info.get('assessment_version') in ('extractive-v2', 'four-agents-v1')
                    current_sources = (info.get('assessment_version') != 'four-agents-v1'
                                       or hmac.compare_digest(info.get('source_fingerprint', ''), source_fingerprint or ''))
                    final_review = {'assessment': assessment, 'reports': reports, 'history': final_history,
                                    'assessment_current': bool(assessment and current_version and current_sources),
                                    'fingerprint': fingerprint, 'can_review': can_review(request.session),
                                    'reports_approved': all(item['status'] == 'approved' for item in reports),
                                    'has_changed': bool(final_history and final_history[0]['review_fingerprint'] != fingerprint)}
                    expected_policy_id = policy_confirmation['link']['id'] if policy_confirmation and policy_confirmation['status']=='confirmed' else None
                    final_review['policy_review_needed'] = bool((policy_confirmation and policy_confirmation['status']=='stale') or (assessment and (assessment['information_considered'] or {}).get('policy_confirmation_id') != expected_policy_id))
                    saved_findings = (assessment['information_considered'] or {}).get('findings', []) if assessment else []
                    source_docs = conn.execute('SELECT id, content_type, file_content FROM claims.claim_document WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall() if saved_findings else []
                    valid_confirmation = (policy_confirmation if assessment and policy_confirmation and policy_confirmation['status']=='confirmed'
                                          and (assessment['information_considered'] or {}).get('policy_confirmation_id') == policy_confirmation['link']['id'] else None)
                    scoped_sources = assessment_sources(selected, damage, evidence, [], valid_confirmation)
                    final_review['findings'] = check_saved_findings(saved_findings, evidence, source_docs, scoped_sources)
                    saved_agents = (assessment['information_considered'] or {}).get('agents') if assessment else None
                    final_review['agents'] = check_saved_agents(saved_agents, evidence, source_docs, scoped_sources)
    except psycopg.Error:
        logger.exception('Unable to load claims backlog')
        raise HTTPException(status_code=503, detail='Database temporarily unavailable') from None
    return templates.TemplateResponse(request=request, name='claims.html', context={
        'claims': rows, 'selected': selected, 'matches': matches, 'policies': policies,
        'damage': damage, 'evidence': evidence, 'documents': documents, 'final_review': final_review, 'queue': queue, 'q': search, 'page': page, 'status': status,
        'policy_confirmation': policy_confirmation, 'policy_confirmation_history':policy_confirmation_history, 'policy_wording_versions': policy_wording_versions, 'corporate_versions':corporate_versions, 'selected_is_golden':selected_is_golden,
        'total': total, 'page_size': page_size,
        'is_evaluator': can_evaluate(request.session),
        'first_decision_enabled': os.getenv('FIRST_DECISION_ENABLED', '').lower() == 'true' and bool(os.getenv('OPENAI_API_KEY')) and bool(os.getenv('OPENAI_MODEL')),
    })


class CorporateVersionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    document_name: str = Field(min_length=1,max_length=200)
    version_label: str = Field(min_length=1,max_length=100)
    source_description: str = Field(min_length=1,max_length=1000)
    content: str = Field(min_length=1,max_length=100000)
    effective_from: date | None = None
    effective_to: date | None = None


@app.post('/corporate-documents/test-version')
def add_test_corporate_version(request: Request, payload: CorporateVersionRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may add test documents.')
    if not all(x.strip() for x in (payload.document_name,payload.version_label,payload.source_description,payload.content)):
        raise HTTPException(status_code=422, detail='Name, version, source and text are required.')
    if payload.effective_from and payload.effective_to and payload.effective_from > payload.effective_to:
        raise HTTPException(status_code=422, detail='The document start date must not follow its end date.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            row = conn.execute('''INSERT INTO claims.corporate_document_version
                (document_name,version_label,source_description,content,effective_from,effective_to,is_test,created_by)
                VALUES (%s,%s,%s,%s,%s,%s,TRUE,%s) RETURNING id''',
                (payload.document_name.strip(),payload.version_label.strip(),payload.source_description.strip(),payload.content,
                 payload.effective_from,payload.effective_to,request.session['user']['sub'])).fetchone()
            conn.commit()
            return {'id':row['id']}
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail='This document name and version already exist.') from None
    except psycopg.Error:
        logger.exception('Unable to save test corporate document')
        raise HTTPException(status_code=503, detail='Document could not be saved.') from None


class PhraseAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field(min_length=1,max_length=2000)
    corporate_ids: list[int] = Field(default_factory=list,max_length=20)


@app.post('/claims/{claim_id}/phrase-analysis')
def run_phrase_analysis(request: Request, claim_id: int, payload: PhraseAnalysisRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may analyze claim sources.')
    if not payload.question.strip() or any(item <= 0 for item in payload.corporate_ids):
        raise HTTPException(status_code=422, detail='Enter a question and valid document selections.')
    try:
        with workflow('phrase_analysis', claim_id):
            return analyze_phrase(claim_id,payload.question.strip(),payload.corporate_ids)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except AssessmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception('Question analysis failed for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Question analysis failed; please try again or review manually.') from None


@app.post('/claims/{claim_id}/mock-sources')
async def scoped_mock_sources(request: Request, claim_id: int):
    """Review-only prototype: one claim assignment, revoked after retrieval."""
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may review mock sources.')
    if claim_id <= 0:
        raise HTTPException(status_code=422, detail='A valid claim number is required.')
    user = request.session['user']
    from scoped_mock_client import scoped_review, ScopedMockError
    try:
        return await scoped_review(claim_id, user['sub'], user['expires_at'])
    except (ScopedMockError, OSError):
        raise HTTPException(status_code=503, detail='Scoped mock sources are unavailable.') from None


@app.get('/claims/{claim_id}/source', response_class=HTMLResponse)
def claim_source(request: Request, claim_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail='Claim source unavailable.') from None
    if not claim:
        raise HTTPException(status_code=404, detail='Claim not found.')
    return templates.TemplateResponse(request=request,name='source_text.html',context={'title':f'Claim #{claim_id}', 'source_text':claim_source_text(claim), 'notice':''})


@app.get('/corporate-documents/{document_id}', response_class=HTMLResponse)
def corporate_document(request: Request, document_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            doc = conn.execute('SELECT * FROM claims.corporate_document_version WHERE id=%s', (document_id,)).fetchone()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail='Corporate document unavailable.') from None
    if not doc:
        raise HTTPException(status_code=404, detail='Corporate document not found.')
    notice = f"{'Test document. ' if doc['is_test'] else ''}Version {doc['version_label']}. Source: {doc['source_description']}"
    return templates.TemplateResponse(request=request,name='source_text.html',context={'title':doc['document_name'], 'source_text':doc['content'], 'notice':notice})


def _claim_record_source(request: Request, claim_id: int, record_id: int, kind: str):
    query = ('SELECT * FROM claims.claim_evidence WHERE claim_id=%s AND id=%s' if kind == 'evidence'
             else 'SELECT * FROM claims.claim_damage WHERE claim_id=%s AND id=%s')
    try:
        with psycopg.connect(connect_timeout=5,row_factory=dict_row,options='-c default_transaction_read_only=on') as conn:
            item = conn.execute(query,(claim_id,record_id)).fetchone()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail='Source record unavailable.') from None
    if not item:
        raise HTTPException(status_code=404, detail='Source not found for this claim.')
    return templates.TemplateResponse(request=request,name='source_text.html',context={'title':f'{kind.title()} #{record_id} · Claim #{claim_id}', 'source_text':claim_source_text(item), 'notice':''})


@app.get('/claims/{claim_id}/vehicle-policy/{policy_id}/source', response_class=HTMLResponse)
def confirmed_vehicle_policy_source(request: Request, claim_id: int, policy_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
            confirmation = current_confirmation(conn, claim) if claim else None
    except psycopg.Error:
        raise HTTPException(status_code=503, detail='Policy source unavailable.') from None
    if not confirmation or confirmation['status'] != 'confirmed' or confirmation['policy']['id'] != policy_id:
        raise HTTPException(status_code=404, detail='Confirmed policy not found for this claim.')
    return templates.TemplateResponse(request=request, name='source_text.html', context={
        'title':f'Confirmed vehicle policy #{policy_id} · Claim #{claim_id}',
        'source_text':claim_source_text(confirmation['policy']), 'notice':'Policy values require human review.'})


@app.get('/claims/{claim_id}/evidence/{record_id}/source-record', response_class=HTMLResponse)
def evidence_source_record(request: Request, claim_id: int, record_id: int):
    return _claim_record_source(request,claim_id,record_id,'evidence')


@app.get('/claims/{claim_id}/damage/{record_id}/source-record', response_class=HTMLResponse)
def damage_source_record(request: Request, claim_id: int, record_id: int):
    return _claim_record_source(request,claim_id,record_id,'damage')


class PolicyConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    policy_id: int = Field(gt=0)
    wording_version_id: int = Field(gt=0)
    vehicle_make: str = Field(min_length=1, max_length=100)
    vehicle_model: str = Field(min_length=1, max_length=100)
    vehicle_year: int = Field(ge=1886, le=2100)
    reason: str = Field(min_length=1, max_length=2000)
    acknowledged: Literal[True]


@app.post('/claims/{claim_id}/policy-confirmation')
def record_policy_confirmation(request: Request, claim_id: int, payload: PolicyConfirmationRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may confirm a policy.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            result = confirm_policy(conn,claim_id,payload.policy_id,payload.wording_version_id,
                payload.vehicle_make,payload.vehicle_model,payload.vehicle_year,payload.reason,request.session['user'])
            conn.commit()
            return {'id':result['id'],'confirmed_at':result['confirmed_at']}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PolicyLinkError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except psycopg.Error:
        logger.exception('Unable to confirm policy for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Policy confirmation could not be saved.') from None


@app.get('/policy-wording/{wording_id}', response_class=HTMLResponse)
def policy_wording(request: Request, wording_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            wording = conn.execute('SELECT * FROM claims.policy_wording_version WHERE id=%s', (wording_id,)).fetchone()
    except psycopg.Error:
        logger.exception('Unable to load policy wording')
        raise HTTPException(status_code=503, detail='Policy wording temporarily unavailable.') from None
    if not wording:
        raise HTTPException(status_code=404, detail='Policy wording not found.')
    return templates.TemplateResponse(request=request, name='policy_wording.html', context={'wording':wording})


@app.get('/claims/{claim_id}/policy-confirmations/{confirmation_id}', response_class=HTMLResponse)
def policy_confirmation_history_detail(request: Request, claim_id: int, confirmation_id: int):
    try:
        with psycopg.connect(connect_timeout=5,row_factory=dict_row,options='-c default_transaction_read_only=on') as conn:
            item = conn.execute('''SELECT c.*,r.reason AS withdrawn_reason,r.reviewer_sub AS withdrawn_sub,
                r.reviewer_email AS withdrawn_by,r.revoked_at FROM claims.claim_policy_confirmation c
                LEFT JOIN claims.claim_policy_revocation r ON r.confirmation_id=c.id WHERE c.id=%s AND c.claim_id=%s''', (confirmation_id,claim_id)).fetchone()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail='Policy confirmation history unavailable.') from None
    if not item:
        raise HTTPException(status_code=404, detail='Policy confirmation not found for this claim.')
    return templates.TemplateResponse(request=request,name='policy_confirmation_history.html',context={'item':item,'claim_id':claim_id})


class PolicyRevocationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirmation_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=2000)


@app.post('/claims/{claim_id}/policy-revocation')
def revoke_policy_confirmation(request: Request, claim_id: int, payload: PolicyRevocationRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may withdraw a policy confirmation.')
    if not payload.reason.strip():
        raise HTTPException(status_code=422, detail='A reason for withdrawing the confirmation is required.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
            if not claim:
                raise HTTPException(status_code=404, detail='Claim not found.')
            current = current_confirmation(conn,claim)
            if not current or current['status']=='revoked' or current['link']['id'] != payload.confirmation_id:
                raise HTTPException(status_code=409, detail='The policy confirmation changed. Reload the claim.')
            actor = request.session['user']
            result = conn.execute('''INSERT INTO claims.claim_policy_revocation (confirmation_id,reason,reviewer_sub,reviewer_email)
                VALUES (%s,%s,%s,%s) RETURNING id''', (payload.confirmation_id,payload.reason.strip(),actor['sub'],actor.get('email'))).fetchone()
            conn.commit()
            return {'id':result['id']}
    except psycopg.Error:
        logger.exception('Unable to withdraw policy confirmation for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Policy confirmation could not be withdrawn.') from None


class ReviewQueueRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['request_information', 'ready_for_review']
    reason: str = Field(default='', max_length=2000)
    expected_event_id: int | None = Field(ge=1)


@app.post('/claims/{claim_id}/review-queue')
def update_review_queue(request: Request, claim_id: int, payload: ReviewQueueRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may update the review queue.')
    reason = payload.reason.strip()
    if payload.action == 'request_information' and not reason:
        raise HTTPException(status_code=422, detail='Describe the information needed before returning the claim to the queue.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            claim = conn.execute('SELECT id FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
            if claim is None:
                raise HTTPException(status_code=404, detail='Claim not found.')
            latest = conn.execute('''SELECT id,event_type FROM claims.claim_review_queue_event
                WHERE claim_id=%s ORDER BY id DESC LIMIT 1''', (claim_id,)).fetchone()
            if (latest['id'] if latest else None) != payload.expected_event_id:
                raise HTTPException(status_code=409, detail='The queue status changed. Reload the claim before continuing.')
            if payload.action == 'ready_for_review' and (not latest or latest['event_type'] != 'information_needed'):
                raise HTTPException(status_code=409, detail='This claim is not currently waiting for information.')
            source_evidence, source_documents = lock_claim_sources(conn, claim_id)
            snapshot_id = save_review_sources(conn, claim_id, 'claim', source_evidence, source_documents)
            action = 'information_needed' if payload.action == 'request_information' else 'ready_for_review'
            actor = request.session['user']
            event = conn.execute('''INSERT INTO claims.claim_review_queue_event
                (claim_id,event_type,reason,reviewer_sub,reviewer_email,source_snapshot_id)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,recorded_at''',
                (claim_id,action,reason,actor['sub'],actor.get('email'),snapshot_id)).fetchone()
            conn.commit()
            return {'status': action, 'event_id': event['id'], 'recorded_at': event['recorded_at']}
    except psycopg.Error:
        logger.exception('Unable to update the review queue for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Queue update could not be saved. Please try again.') from None


@app.get('/review-insights', response_class=HTMLResponse)
def review_insights_page(request: Request, population: Literal['non_golden', 'golden'] = 'non_golden'):
    if not can_evaluate(request.session):
        raise HTTPException(status_code=403, detail='Only designated evaluators may view evaluation insights.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                             options='-c default_transaction_read_only=on') as conn:
            has_registry = bool(conn.execute("SELECT to_regclass('test_fixtures.golden_claims') AS registry").fetchone()['registry'])
            rows = []
            if has_registry or population == 'non_golden':
                join = 'LEFT JOIN test_fixtures.golden_claims f ON f.claim_id=d.claim_id' if has_registry else ''
                where = ("WHERE f.claim_id IS NOT NULL" if population == 'golden' else "WHERE f.claim_id IS NULL") if has_registry else ''
                rows = conn.execute('''WITH latest AS (
                    SELECT DISTINCT ON (claim_id) * FROM claims.claim_final_decision ORDER BY claim_id,id DESC
                ) SELECT d.id,d.claim_id,d.assessment_id,d.decision,d.note,d.review_fingerprint,d.decided_at,
                    a.recommendation,a.certainty_score,a.model_version,a.policy_version,
                    a.information_considered->>'rule_reason' AS rule_reason,
                    (SELECT id FROM claims.claim_assessment x WHERE x.claim_id=d.claim_id ORDER BY assessed_at DESC,id DESC LIMIT 1) AS latest_assessment_id
                    FROM latest d JOIN claims.claim_assessment a ON a.id=d.assessment_id AND a.claim_id=d.claim_id
                ''' + join + ' ' + where + ' ORDER BY d.id DESC LIMIT 201').fetchall()
            truncated = len(rows) > 200
            rows = rows[:200]
            for item in rows:
                reports = claim_police_status(conn, item['claim_id'])
                fingerprint = claim_review_fingerprint(item['assessment_id'], reports, claim_source_fingerprint(conn, item['claim_id']))
                latest_queue = conn.execute('''SELECT event_type,final_decision_id FROM claims.claim_review_queue_event
                    WHERE claim_id=%s ORDER BY id DESC LIMIT 1''', (item['claim_id'],)).fetchone()
                queue_current = not latest_queue or (latest_queue['event_type'] == 'decision_recorded' and latest_queue['final_decision_id'] == item['id'])
                item['current'] = queue_current and item['assessment_id'] == item['latest_assessment_id'] and hmac.compare_digest(item['review_fingerprint'], fingerprint)
            summary = summarize_decisions(rows)
    except psycopg.Error:
        logger.exception('Unable to load review insights')
        raise HTTPException(status_code=503, detail='Evaluation insights temporarily unavailable.') from None
    return templates.TemplateResponse(request=request, name='review_insights.html', context={
        'population': population, 'has_registry': has_registry, 'truncated': truncated, 'summary': summary,
    })


@app.post('/claims/{claim_id}/first-decision')
def run_first_decision(claim_id: int):
    import os
    if os.getenv('FIRST_DECISION_ENABLED', '').lower() != 'true':
        raise HTTPException(status_code=503, detail='First-decision processing is not enabled.')
    from first_decision import AssessmentError, assess_claim
    try:
        with workflow('first_decision', claim_id):
            result = assess_claim(claim_id)
            emit('assessment.saved', claim_id=claim_id, assessment_id=result['id'],
                 recommendation=result['recommendation'])
            return result
    except LookupError:
        raise HTTPException(status_code=404, detail='Claim not found.') from None
    except AssessmentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception('First-decision processing failed for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='First-decision processing failed. No assessment was saved; try again or review manually.') from None


class FinalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['cover', 'do_not_cover']
    assessment_id: int = Field(gt=0)
    expected_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    acknowledged: Literal[True]
    expected_queue_event_id: int | None = Field(ge=1)
    note: str = Field(min_length=1, max_length=2000)

    @field_validator('note')
    @classmethod
    def require_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('A reason is required for every final decision.')
        return value


@app.post('/claims/{claim_id}/final-decision')
def submit_final_decision(request: Request, claim_id: int, payload: FinalDecisionRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated reviewers may record a final coverage decision.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            claim = conn.execute('SELECT id FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
            if claim is None:
                raise HTTPException(status_code=404, detail='Claim not found.')
            latest_queue = conn.execute('''SELECT id,event_type FROM claims.claim_review_queue_event
                WHERE claim_id=%s ORDER BY id DESC LIMIT 1''', (claim_id,)).fetchone()
            if (latest_queue['id'] if latest_queue else None) != payload.expected_queue_event_id:
                raise HTTPException(status_code=409, detail='The queue status changed. Reload the claim before recording a final decision.')
            if latest_queue and latest_queue['event_type'] == 'information_needed':
                raise HTTPException(status_code=409, detail='The claim is waiting for information. Move it back to review before recording a final decision.')
            assessment = conn.execute('''SELECT id, information_considered FROM claims.claim_assessment WHERE claim_id=%s
                ORDER BY assessed_at DESC, id DESC LIMIT 1''', (claim_id,)).fetchone()
            if not assessment or assessment['id'] != payload.assessment_id:
                raise HTTPException(status_code=409, detail='The first-decision assessment changed or is missing. Reload and review the latest assessment.')
            if (assessment['information_considered'] or {}).get('assessment_version') not in ('extractive-v2', 'four-agents-v1'):
                raise HTTPException(status_code=409, detail='This earlier assessment may contain unreliable coverage wording. Run a current first-decision assessment before recording a final decision.')
            full_claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
            confirmation = current_confirmation(conn,full_claim)
            expected_policy_id = confirmation['link']['id'] if confirmation and confirmation['status']=='confirmed' else None
            if (confirmation and confirmation['status']=='stale') or (assessment['information_considered'] or {}).get('policy_confirmation_id') != expected_policy_id:
                raise HTTPException(status_code=409, detail='The policy confirmation is stale or not reflected in the assessment. Confirm it and run first decision again.')
            source_evidence, source_documents = lock_claim_sources(conn, claim_id)
            reports = claim_police_status(conn, claim_id)
            source_fingerprint = claim_source_fingerprint(conn, claim_id)
            if ((assessment['information_considered'] or {}).get('assessment_version') == 'four-agents-v1'
                    and not hmac.compare_digest((assessment['information_considered'] or {}).get('source_fingerprint', ''), source_fingerprint)):
                raise HTTPException(status_code=409, detail='The sources changed after the assessment. Run first decision again before recording a final decision.')
            fingerprint = claim_review_fingerprint(assessment['id'], reports, source_fingerprint)
            if not hmac.compare_digest(fingerprint, payload.expected_fingerprint):
                raise HTTPException(status_code=409, detail='The claim, assessment, or evidence changed. Reload and review the latest information.')
            if any(report['status'] != 'approved' for report in reports):
                raise HTTPException(status_code=409, detail='Every police report on this claim must have a current reviewer approval first.')
            latest = conn.execute('''SELECT decision, review_fingerprint FROM claims.claim_final_decision
                WHERE claim_id=%s ORDER BY id DESC LIMIT 1''', (claim_id,)).fetchone()
            if latest and latest['decision'] == payload.decision and latest['review_fingerprint'] == fingerprint:
                raise HTTPException(status_code=409, detail='This coverage decision has already been recorded for the current review.')
            snapshot_id = save_review_sources(conn, claim_id, 'claim', source_evidence, source_documents)
            actor = request.session['user']
            result = conn.execute('''INSERT INTO claims.claim_final_decision
                (claim_id, assessment_id, decision, reviewer_sub, reviewer_email, note, police_review_snapshot, review_fingerprint, source_snapshot_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,decided_at''',
                (claim_id,assessment['id'],payload.decision,actor['sub'],actor.get('email'),payload.note.strip(),Jsonb(reports),fingerprint,snapshot_id)).fetchone()
            conn.execute('''INSERT INTO claims.claim_review_queue_event
                (claim_id,event_type,reason,reviewer_sub,reviewer_email,final_decision_id,source_snapshot_id)
                VALUES (%s,'decision_recorded',%s,%s,%s,%s,%s)''',
                (claim_id,payload.note,actor['sub'],actor.get('email'),result['id'],snapshot_id))
            conn.commit()
            return {'decision': payload.decision, 'decision_id': result['id'], 'decided_at': result['decided_at']}
    except psycopg.Error:
        logger.exception('Unable to record final coverage decision for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='The decision could not be saved. Please try again.') from None


@app.get('/claims/{claim_id}/latest-assessment')
def latest_assessment(claim_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                             options='-c default_transaction_read_only=on') as conn:
            item = conn.execute(
                """SELECT id, claim_id, recommendation, certainty_score, explanation,
                          information_considered, supporting_evidence, conflicting_evidence,
                          missing_information, assessed_at
                   FROM claims.claim_assessment WHERE claim_id=%s
                   ORDER BY assessed_at DESC, id DESC LIMIT 1""", (claim_id,)
            ).fetchone()
            if item:
                saved_findings = (item['information_considered'] or {}).get('findings', [])
                if saved_findings:
                    source_evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id=%s', (claim_id,)).fetchall()
                    source_docs = conn.execute('SELECT id, content_type, file_content FROM claims.claim_document WHERE claim_id=%s', (claim_id,)).fetchall()
                    source_claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s', (claim_id,)).fetchone()
                    confirmation = current_confirmation(conn,source_claim) if source_claim else None
                    valid_confirmation = (confirmation if confirmation and confirmation['status']=='confirmed'
                                          and (item['information_considered'] or {}).get('policy_confirmation_id') == confirmation['link']['id'] else None)
                    source_damage = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id=%s ORDER BY id', (claim_id,)).fetchall()
                    scoped_sources = assessment_sources(source_claim, source_damage, source_evidence, [], valid_confirmation) if source_claim else {}
                    item['findings'] = check_saved_findings(saved_findings, source_evidence, source_docs, scoped_sources)
                    item['agents'] = check_saved_agents((item['information_considered'] or {}).get('agents'), source_evidence, source_docs, scoped_sources)
                else:
                    item['findings'] = []
    except psycopg.Error:
        logger.exception('Unable to load assessment for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Assessment temporarily unavailable.') from None
    if item is None:
        raise HTTPException(status_code=404, detail='No assessment found.')
    info = item.pop('information_considered')
    item['rule_reason'] = info.get('rule_reason', '')
    item['evidence_references'] = info.get('evidence_references', [])
    item['evidence_excerpts'] = info.get('evidence_excerpts', [])
    item['police_review_status'] = info.get('police_review_status', [])
    item['assessment_version'] = info.get('assessment_version', 'legacy')
    item['policy_link_verified'] = info.get('policy_link_verified', False)
    return item


@app.get('/claims/{claim_id}/evidence/{evidence_id}', response_class=HTMLResponse)
def evidence_detail(request: Request, claim_id: int, evidence_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                             options='-c default_transaction_read_only=on') as conn:
            evidence = conn.execute(
                'SELECT * FROM claims.claim_evidence WHERE claim_id = %s AND id = %s',
                (claim_id, evidence_id),
            ).fetchone()
            if evidence is None:
                raise HTTPException(status_code=404, detail='Evidence not found for this claim.')
            documents = conn.execute(
                'SELECT * FROM claims.claim_document WHERE claim_id = %s AND evidence_id = %s ORDER BY id',
                (claim_id, evidence_id),
            ).fetchall()
            review = None
            if is_police_report(evidence):
                fingerprint = report_fingerprint(evidence, documents)
                history = conn.execute('''SELECT action, reviewer_sub, reviewer_email, note, reviewed_at, evidence_fingerprint, source_snapshot_id
                    FROM claims.police_investigation_review WHERE claim_id=%s AND evidence_id=%s
                    ORDER BY id DESC LIMIT 20''', (claim_id, evidence_id)).fetchall()
                review = {'status': review_status(history[0] if history else None, fingerprint),
                          'fingerprint': fingerprint, 'history': history, 'can_review': can_review(request.session),
                          'has_content': bool((evidence.get('evidence_description') or '').strip()) or bool(documents)}
    except psycopg.Error:
        logger.exception('Unable to load evidence for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Evidence temporarily unavailable.') from None
    return templates.TemplateResponse(request=request, name='evidence.html', context={
        'claim_id': claim_id, 'evidence': evidence, 'documents': documents, 'review': review,
    })


class PoliceReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['approve', 'withdraw']
    expected_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    note: str = Field(default='', max_length=2000)


@app.post('/claims/{claim_id}/evidence/{evidence_id}/police-review')
def submit_police_review(request: Request, claim_id: int, evidence_id: int, payload: PoliceReviewRequest):
    if not can_review(request.session):
        raise HTTPException(status_code=403, detail='Only designated police investigation reviewers may record a review.')
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
            claim = conn.execute('SELECT id FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
            if claim is None:
                raise HTTPException(status_code=404, detail='Claim not found.')
            source_evidence, source_documents = lock_claim_sources(conn, claim_id)
            evidence = next((item for item in source_evidence if item['id'] == evidence_id), None)
            if evidence is None or not is_police_report(evidence):
                raise HTTPException(status_code=404, detail='Police report not found for this claim.')
            documents = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s AND evidence_id=%s ORDER BY id FOR SHARE',
                                     (claim_id, evidence_id)).fetchall()
            fingerprint = report_fingerprint(evidence, documents)
            if not hmac.compare_digest(fingerprint, payload.expected_fingerprint):
                raise HTTPException(status_code=409, detail='The report or its documents changed. Reload and review the current version.')
            if not (evidence.get('evidence_description') or '').strip() and not documents:
                raise HTTPException(status_code=409, detail='There is no report content to review.')
            latest = conn.execute('''SELECT action, evidence_fingerprint FROM claims.police_investigation_review
                                     WHERE claim_id=%s AND evidence_id=%s ORDER BY id DESC LIMIT 1''',
                                  (claim_id, evidence_id)).fetchone()
            status = review_status(latest, fingerprint)
            if payload.action == 'approve' and status == 'approved':
                raise HTTPException(status_code=409, detail='This version is already approved.')
            if payload.action == 'withdraw' and status != 'approved':
                raise HTTPException(status_code=409, detail='There is no current approval to withdraw.')
            if not payload.note.strip():
                raise HTTPException(status_code=422, detail='A reason is required for the police investigation review.')
            snapshot_id = save_review_sources(conn, claim_id, 'police_report',
                [item for item in source_evidence if item['id'] == evidence_id],
                [item for item in source_documents if item['evidence_id'] == evidence_id])
            actor = request.session['user']
            action = 'approved' if payload.action == 'approve' else 'withdrawn'
            result = conn.execute('''INSERT INTO claims.police_investigation_review
                (claim_id,evidence_id,action,reviewer_sub,reviewer_email,note,evidence_fingerprint,source_snapshot_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,reviewed_at''',
                (claim_id,evidence_id,action,actor['sub'],actor.get('email'),payload.note.strip(),fingerprint,snapshot_id)).fetchone()
            conn.commit()
            return {'status': action, 'review_id': result['id'], 'reviewed_at': result['reviewed_at']}
    except psycopg.Error:
        logger.exception('Unable to record police investigation review for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Review could not be saved. Please try again.') from None


@app.get('/claims/{claim_id}/review-snapshots/{snapshot_id}', response_class=HTMLResponse)
def review_snapshot(request: Request, claim_id: int, snapshot_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            snapshot = conn.execute('SELECT id,claim_id,scope,evidence,policy_context,captured_at FROM claims.review_source_snapshot WHERE id=%s AND claim_id=%s', (snapshot_id,claim_id)).fetchone()
            if not snapshot:
                raise HTTPException(status_code=404, detail='Review source history not found for this claim.')
            documents = conn.execute('''SELECT id,source_document_id,evidence_id,damage_id,document_type,file_name,content_sha256
                FROM claims.review_source_document WHERE snapshot_id=%s AND claim_id=%s ORDER BY id''', (snapshot_id,claim_id)).fetchall()
    except psycopg.Error:
        logger.exception('Unable to load review source history for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Review source history temporarily unavailable.') from None
    return templates.TemplateResponse(request=request, name='review_snapshot.html', context={'claim_id':claim_id,'snapshot':snapshot,'documents':documents})


@app.get('/claims/{claim_id}/review-snapshots/{snapshot_id}/documents/{document_id}')
def review_snapshot_document(claim_id: int, snapshot_id: int, document_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            document = conn.execute('''SELECT file_name,content_type,file_content FROM claims.review_source_document
                WHERE claim_id=%s AND snapshot_id=%s AND id=%s''', (claim_id,snapshot_id,document_id)).fetchone()
    except psycopg.Error:
        logger.exception('Unable to load historic document for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Historic document temporarily unavailable.') from None
    if document is None:
        raise HTTPException(status_code=404, detail='Historic document not found for this claim.')
    return _document_response(document, document_id)


@app.get('/claims/{claim_id}/documents/{document_id}')
def claim_document(claim_id: int, document_id: int):
    try:
        with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                             options='-c default_transaction_read_only=on') as conn:
            document = conn.execute(
                'SELECT file_name, content_type, file_content FROM claims.claim_document WHERE claim_id = %s AND id = %s',
                (claim_id, document_id),
            ).fetchone()
    except psycopg.Error:
        logger.exception('Unable to load document for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Document temporarily unavailable.') from None
    if document is None:
        raise HTTPException(status_code=404, detail='Document not found for this claim.')
    return _document_response(document, document_id)


def _document_response(document, document_id):
    import re
    kind = (document['content_type'] or '').split(';', 1)[0].strip().lower()
    # Never serve HTML, SVG or other active content under its supplied type.
    if kind.startswith('text/'):
        mime, disposition = 'text/plain; charset=utf-8', 'inline'
    elif kind in ('application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp'):
        mime, disposition = kind, 'inline'
    else:
        mime, disposition = 'application/octet-stream', 'attachment'
    filename = re.sub(r'[^A-Za-z0-9._-]', '_', document['file_name'] or '')[:120] or f'document-{document_id}'
    return Response(content=bytes(document['file_content']), media_type=mime, headers={
        'Content-Disposition': f'{disposition}; filename="{filename}"',
        'Content-Security-Policy': "sandbox; default-src 'none'",
        'X-Content-Type-Options': 'nosniff',
        'Cache-Control': 'no-store',
    })
