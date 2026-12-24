import logging
import os
import hmac

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi import HTTPException, Query, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

from police_review import (can_review, can_evaluate, is_police_report, report_fingerprint, review_status,
                           claim_police_status, claim_review_fingerprint, claim_source_fingerprint)
from psycopg.types.json import Jsonb
from review_insights import summarize_decisions

import psycopg
from psycopg.rows import dict_row

templates = Jinja2Templates(directory="templates")
logger = logging.getLogger(__name__)

app = FastAPI(title="Auto Claims Website")

from auth import configure_auth
configure_auth(app)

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
                page: int = Query(default=1, ge=1)):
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
            params = (search, pattern, pattern, pattern, pattern)
            total = conn.execute('SELECT count(*) AS n FROM claims.claim c ' + where, params).fetchone()['n']
            rows = conn.execute('''SELECT c.id, c.claimant_first_name, c.claimant_last_name,
                c.incident_datetime, c.incident_city, c.incident_state, c.total_claim_amt
                FROM claims.claim c ''' + where + ''' ORDER BY c.incident_datetime DESC NULLS LAST, c.id DESC
                LIMIT %s OFFSET %s''', (*params, page_size, (page - 1) * page_size)).fetchall()
            selected = None
            matches, policies, damage, evidence, documents = [], [], [], [], []
            final_review = None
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
                    damage = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    documents = conn.execute('SELECT id, document_type, file_name, content_type, evidence_id, damage_id FROM claims.claim_document WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
                    assessment = conn.execute('''SELECT id, recommendation, certainty_score, explanation, information_considered, assessed_at
                        FROM claims.claim_assessment WHERE claim_id=%s ORDER BY assessed_at DESC, id DESC LIMIT 1''', (claim_id,)).fetchone()
                    reports = claim_police_status(conn, claim_id)
                    final_history = conn.execute('''SELECT id, assessment_id, decision, reviewer_sub, reviewer_email,
                        note, review_fingerprint, decided_at FROM claims.claim_final_decision
                        WHERE claim_id=%s ORDER BY id DESC LIMIT 20''', (claim_id,)).fetchall()
                    fingerprint = claim_review_fingerprint(assessment['id'], reports, claim_source_fingerprint(conn, claim_id)) if assessment else None
                    final_review = {'assessment': assessment, 'reports': reports, 'history': final_history,
                                    'assessment_current': bool(assessment and (assessment['information_considered'] or {}).get('assessment_version') == 'extractive-v2'),
                                    'fingerprint': fingerprint, 'can_review': can_review(request.session),
                                    'reports_approved': all(item['status'] == 'approved' for item in reports),
                                    'has_changed': bool(final_history and final_history[0]['review_fingerprint'] != fingerprint)}
    except psycopg.Error:
        logger.exception('Unable to load claims backlog')
        raise HTTPException(status_code=503, detail='Database temporarily unavailable') from None
    return templates.TemplateResponse(request=request, name='claims.html', context={
        'claims': rows, 'selected': selected, 'matches': matches, 'policies': policies,
        'damage': damage, 'evidence': evidence, 'documents': documents, 'final_review': final_review, 'q': search, 'page': page,
        'total': total, 'page_size': page_size,
        'is_evaluator': can_evaluate(request.session),
        'first_decision_enabled': os.getenv('FIRST_DECISION_ENABLED', '').lower() == 'true' and bool(os.getenv('OPENAI_API_KEY')) and bool(os.getenv('OPENAI_MODEL')),
    })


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
                item['current'] = item['assessment_id'] == item['latest_assessment_id'] and hmac.compare_digest(item['review_fingerprint'], fingerprint)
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
        return assess_claim(claim_id)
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
            assessment = conn.execute('''SELECT id, information_considered FROM claims.claim_assessment WHERE claim_id=%s
                ORDER BY assessed_at DESC, id DESC LIMIT 1''', (claim_id,)).fetchone()
            if not assessment or assessment['id'] != payload.assessment_id:
                raise HTTPException(status_code=409, detail='The first-decision assessment changed or is missing. Reload and review the latest assessment.')
            if (assessment['information_considered'] or {}).get('assessment_version') != 'extractive-v2':
                raise HTTPException(status_code=409, detail='This earlier assessment may contain unreliable coverage wording. Run a current first-decision assessment before recording a final decision.')
            conn.execute("SELECT id FROM claims.claim_evidence WHERE claim_id=%s AND regexp_replace(lower(trim(evidence_type)), '[ -]+', '_', 'g')='police_report' ORDER BY id FOR SHARE", (claim_id,)).fetchall()
            reports = claim_police_status(conn, claim_id)
            fingerprint = claim_review_fingerprint(assessment['id'], reports, claim_source_fingerprint(conn, claim_id))
            if not hmac.compare_digest(fingerprint, payload.expected_fingerprint):
                raise HTTPException(status_code=409, detail='The claim, assessment, or evidence changed. Reload and review the latest information.')
            if any(report['status'] != 'approved' for report in reports):
                raise HTTPException(status_code=409, detail='Every police report on this claim must have a current reviewer approval first.')
            latest = conn.execute('''SELECT decision, review_fingerprint FROM claims.claim_final_decision
                WHERE claim_id=%s ORDER BY id DESC LIMIT 1''', (claim_id,)).fetchone()
            if latest and latest['decision'] == payload.decision and latest['review_fingerprint'] == fingerprint:
                raise HTTPException(status_code=409, detail='This coverage decision has already been recorded for the current review.')
            actor = request.session['user']
            result = conn.execute('''INSERT INTO claims.claim_final_decision
                (claim_id, assessment_id, decision, reviewer_sub, reviewer_email, note, police_review_snapshot, review_fingerprint)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,decided_at''',
                (claim_id,assessment['id'],payload.decision,actor['sub'],actor.get('email'),payload.note.strip(),Jsonb(reports),fingerprint)).fetchone()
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
                history = conn.execute('''SELECT action, reviewer_sub, reviewer_email, note, reviewed_at, evidence_fingerprint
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
            evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id=%s AND id=%s FOR UPDATE',
                                    (claim_id, evidence_id)).fetchone()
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
            actor = request.session['user']
            action = 'approved' if payload.action == 'approve' else 'withdrawn'
            result = conn.execute('''INSERT INTO claims.police_investigation_review
                (claim_id,evidence_id,action,reviewer_sub,reviewer_email,note,evidence_fingerprint)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id,reviewed_at''',
                (claim_id,evidence_id,action,actor['sub'],actor.get('email'),payload.note.strip(),fingerprint)).fetchone()
            conn.commit()
            return {'status': action, 'review_id': result['id'], 'reviewed_at': result['reviewed_at']}
    except psycopg.Error:
        logger.exception('Unable to record police investigation review for claim %s', claim_id)
        raise HTTPException(status_code=503, detail='Review could not be saved. Please try again.') from None


@app.get('/claims/{claim_id}/documents/{document_id}')
def claim_document(claim_id: int, document_id: int):
    import re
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
