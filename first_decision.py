"""First-decision preparation for the development claims app.

The LLM summarizes evidence; deterministic checks set the recommendation.
This module does not make final coverage decisions.
"""
import json
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import psycopg

from activity_log import emit
from four_agents import run_four_agents

from police_review import claim_police_status, claim_source_fingerprint
from policy_link import current_confirmation, matching_members


class EvidenceExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    quote: str


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    finding: str
    sources: list[EvidenceExcerpt]


class EvidenceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]
    certainty_score: float = Field(ge=0, le=100)


class AssessmentError(Exception):
    pass


def _json(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def source_record_text(record):
    """Canonical text identical to the reviewer-facing source record."""
    return json.dumps(dict(record), default=_json, ensure_ascii=False, sort_keys=True, indent=2)


def assessment_sources(claim, damage, evidence, documents, confirmed=None):
    sources = {f"claim:{claim['id']}": source_record_text(claim)}
    for item in damage:
        sources[f"damage:{item['id']}"] = source_record_text(item)
    for item in evidence:
        sources[f"evidence:{item['id']}"] = item.get('evidence_description') or ''
        sources[f"evidence_record:{item['id']}"] = source_record_text(item)
    for item in documents:
        sources[f"document:{item['id']}"] = item['text']
    if confirmed:
        sources[f"policy:{confirmed['wording']['id']}"] = confirmed['wording']['content']
        sources[f"vehicle_policy:{confirmed['policy']['id']}"] = source_record_text(confirmed['policy'])
    return sources


def _read_guidance():
    files = [Path('agent-guidelines/evidence-handling-v1.md'),
             Path('agent-guidelines/human-review-v1.md'),
             Path('policy-rules/claim-eligibility-v1.md'),
             Path('policy-rules/collision-v1.md')]
    return '\n\n'.join('\n'.join(line for line in p.read_text(encoding='utf-8').splitlines() if not line.startswith('Status:')) for p in files)


def _prepare_documents(documents):
    result = []
    for doc in documents:
        item = dict(doc)
        content = item.pop('file_content')
        if not (item['content_type'] or '').lower().split(';', 1)[0].strip().startswith('text/'):
            raise AssessmentError(f"Document {item['id']} has a format that is not supported yet.")
        try:
            item['text'] = bytes(content).decode('utf-8')
        except (UnicodeDecodeError, TypeError):
            raise AssessmentError(f"Document {item['id']} is not readable UTF-8 text.") from None
        result.append(item)
    return result


def validate_evidence_excerpts(excerpts, evidence, documents, additional_sources=None):
    """Accept only exact quotations from source records belonging to this claim."""
    source_texts = {f"evidence:{x['id']}": x.get('evidence_description') or '' for x in evidence}
    source_texts.update({f"document:{x['id']}": x['text'] for x in documents})
    source_texts.update(additional_sources or {})
    available_sources = {ref: body for ref, body in source_texts.items() if body.strip()}
    result = []
    for item in excerpts:
        if item.source_id not in available_sources or not item.quote.strip() or item.quote not in available_sources[item.source_id]:
            raise AssessmentError('The model returned an unverifiable evidence excerpt; no assessment was saved.')
        result.append({'source_id': item.source_id, 'quote': item.quote})
    if available_sources and not result:
        raise AssessmentError('The model did not provide a verifiable evidence excerpt; no assessment was saved.')
    return result


def validate_findings(findings, evidence, documents, additional_sources=None):
    """Require a claim-owned source and exact quotation for every AI finding."""
    result = []
    for finding in findings:
        if not finding.finding.strip() or not finding.sources:
            raise AssessmentError('The model returned a finding without a source and quotation; no assessment was saved.')
        sources = validate_evidence_excerpts(finding.sources, evidence, documents, additional_sources)
        result.append({'finding': finding.finding.strip(), 'sources': sources})
    if not result and (any((e.get('evidence_description') or '').strip() for e in evidence)
                       or any((d.get('text') or '').strip() for d in documents)
                       or any((text or '').strip() for text in (additional_sources or {}).values())):
        raise AssessmentError('The model did not provide sourced findings; no assessment was saved.')
    return result


def check_saved_findings(findings, evidence, documents, additional_sources=None):
    """Recheck saved quotations against current claim-owned sources before display."""
    readable_documents = []
    for document in documents:
        try:
            readable_documents.extend(_prepare_documents([document]))
        except AssessmentError:
            continue
    checked = []
    for item in findings:
        try:
            finding = Finding.model_validate(item)
            validated = validate_findings([finding], evidence, readable_documents, additional_sources)[0]
            validated['verified'] = True
            checked.append(validated)
        except (AssessmentError, ValueError, TypeError):
            checked.append({'finding': '', 'sources': [], 'verified': False})
    return checked


def check_saved_agents(data, evidence, documents, additional_sources=None):
    """Recheck every displayed agent quotation against current scoped sources."""
    if not isinstance(data, dict):
        return None
    result = {}
    for role in ('document_intake', 'coverage_check', 'decision_draft'):
        stage = data.get(role) if isinstance(data.get(role), dict) else {}
        entries = stage.get('findings') if isinstance(stage.get('findings'), list) else []
        result[role] = {'findings': check_saved_findings(entries, evidence, documents, additional_sources)}
    coverage = data.get('coverage_check') if isinstance(data.get('coverage_check'), dict) else {}
    result['coverage_check']['status'] = coverage.get('status', 'unknown')
    stage = data.get('claim_assessment') if isinstance(data.get('claim_assessment'), dict) else {}
    flags = stage.get('flags') if isinstance(stage.get('flags'), list) else []
    cleaned = [{'finding': flag.get('finding', ''), 'sources': flag.get('sources', [])}
               if isinstance(flag, dict) else {} for flag in flags]
    checked = check_saved_findings(cleaned, evidence, documents, additional_sources)
    allowed = {'fraud_indicator', 'total_loss', 'injury'}
    for original, item in zip(flags, checked):
        category = original.get('category') if isinstance(original, dict) else None
        item['category'] = category if category in allowed else 'unknown'
    result['claim_assessment'] = {'flags': checked}
    return result


def determine_recommendation(claim, members, confirmation=None):
    # No member is a flag for refusal under the documented eligibility rule.
    if not members:
        return 'do_not_cover', 'The claimant identity does not match a member on first name, last name, and birthday; verify missing or inconsistent information.'
    if confirmation and confirmation.get('status') == 'confirmed':
        policy = confirmation['policy']
        if not policy.get('start_date') or not policy.get('end_date'):
            return 'do_not_cover', 'The confirmed vehicle policy is missing a coverage start or end date; flag for human review.'
        return 'refer_for_human_review', 'The reviewer confirmed a vehicle policy and wording version. Coverage and exclusions require human review.'
    # The schema lacks claim vehicle details and a claim-to-policy link. A member
    # can own several vehicles; neither an LLM inference nor a single policy proves
    # which one was involved. Do not fabricate coverage, dates, or a match.
    return 'refer_for_human_review', 'The claim does not contain a structured vehicle identifier or a confirmed link to the applicable vehicle policy.'


def assess_claim(claim_id, client=None):
    model = os.getenv('OPENAI_MODEL', '').strip()
    if not os.getenv('OPENAI_API_KEY') or not model:
        raise AssessmentError('OpenAI API key and model are not configured.')
    with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
        claim = conn.execute('SELECT * FROM claims.claim WHERE id = %s', (claim_id,)).fetchone()
        if not claim:
            raise LookupError('Claim not found.')
        members = conn.execute('''SELECT * FROM claims.member WHERE lower(trim(first_name)) = lower(trim(%s))
            AND lower(trim(last_name)) = lower(trim(%s)) AND birthday = %s ORDER BY id''',
            (claim['claimant_first_name'], claim['claimant_last_name'], claim['claimant_birthday'])).fetchall()
        policies = conn.execute('SELECT * FROM claims.mem_policy WHERE mem_id = ANY(%s) ORDER BY id',
                                ([m['id'] for m in members],)).fetchall() if members else []
        damages = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
        evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
        documents = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id = %s ORDER BY id', (claim_id,)).fetchall()
        police_reviews = [{key: item[key] for key in ('evidence_id', 'document_id', 'status') if key in item}
                          for item in claim_police_status(conn, claim_id)]
        documents = _prepare_documents(documents)
        confirmation = current_confirmation(conn, claim)
        confirmed = confirmation if confirmation and confirmation['status'] == 'confirmed' else None
        recommendation, reason = determine_recommendation(claim, members, confirmed)
        context = {'claim': claim, 'matching_members': members, 'member_policies': [confirmed['policy']] if confirmed else [],
                   'confirmed_policy_wording': confirmed['wording'] if confirmed else None,
                   'damages': damages, 'evidence': evidence, 'documents': documents,
                   'police_review_status': police_reviews,
                   'fixed_recommendation': recommendation, 'fixed_reason': reason}
        if client is None:
            from openai import OpenAI
            client = OpenAI(timeout=60.0, max_retries=0)
        initial_sources = assessment_sources(claim, damages, evidence, documents, confirmed)
        try:
            agents = run_four_agents(client, model, claim_id, {'incident_city':claim.get('incident_city'),
                                     'incident_state':claim.get('incident_state'), 'police_review_status':police_reviews}, initial_sources,
                                     confirmed['wording'] if confirmed else None, _read_guidance(),
                                     recommendation, reason)
        except Exception as exc:
            emit('agent.workflow.failed', claim_id=claim_id, error_type=type(exc).__name__)
            raise AssessmentError('The four-agent assessment could not be completed; no assessment was saved.') from None
        recommendation, reason = agents['recommendation'], agents['reason']
        # The model call can take time. Re-read and lock sources so a quote is
        # validated against the claim-owned records that exist when it is saved.
        live_claim = conn.execute('SELECT * FROM claims.claim WHERE id=%s FOR UPDATE', (claim_id,)).fetchone()
        current_evidence = conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id = %s ORDER BY id FOR SHARE', (claim_id,)).fetchall()
        current_documents = _prepare_documents(conn.execute('SELECT * FROM claims.claim_document WHERE claim_id = %s ORDER BY id FOR SHARE', (claim_id,)).fetchall())
        current_damage = conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id = %s ORDER BY id FOR SHARE', (claim_id,)).fetchall()
        live_members = matching_members(conn, live_claim, lock=True) if live_claim else []
        current_policies = conn.execute('SELECT * FROM claims.mem_policy WHERE mem_id = ANY(%s) ORDER BY id FOR SHARE',
                                        ([m['id'] for m in live_members],)).fetchall() if live_members else []
        if (live_claim != claim or current_evidence != evidence or current_documents != documents
                or current_damage != damages or live_members != members or current_policies != policies):
            raise AssessmentError('Claim, member, policy, or source records changed during analysis; no assessment was saved.')
        if confirmed:
            conn.execute('SELECT id FROM claims.mem_policy WHERE id=%s FOR SHARE', (confirmed['policy']['id'],)).fetchone()
            conn.execute('SELECT id FROM claims.policy_wording_version WHERE id=%s FOR SHARE', (confirmed['wording']['id'],)).fetchone()
        live_police_reviews = [{key: item[key] for key in ('evidence_id', 'document_id', 'status') if key in item}
                               for item in claim_police_status(conn, claim_id)]
        if live_police_reviews != police_reviews:
            raise AssessmentError('Police review status changed during analysis; no assessment was saved.')
        live_confirmation = current_confirmation(conn,live_claim)
        expected_id = confirmed['link']['id'] if confirmed else None
        actual_id = live_confirmation['link']['id'] if live_confirmation and live_confirmation['status']=='confirmed' else None
        if expected_id != actual_id:
            raise AssessmentError('The confirmed policy changed during analysis; no assessment was saved.')
        live_sources = assessment_sources(live_claim, current_damage, current_evidence, current_documents,
                                          live_confirmation if actual_id else None)
        if live_sources != initial_sources:
            raise AssessmentError('Claim source material changed during analysis; no assessment was saved.')
        findings = validate_findings([Finding.model_validate(item) for item in agents['findings']],
                                    current_evidence, current_documents, live_sources)
        excerpts = [source for finding in findings for source in finding['sources']]
        refs = list(dict.fromkeys(item['source_id'] for item in excerpts))
        explanation = (('The reviewer confirmed a policy and wording version. Coverage is not confirmed. '
                       if confirmed else 'The applicable policy has not been verified for this claim. Collision coverage is not confirmed. ') + reason)
        snapshot = {'claim_id': claim_id, 'member_ids': [x['id'] for x in members],
                    'policy_ids': [x['id'] for x in policies], 'damage_ids': [x['id'] for x in damages],
                    'evidence_ids': [x['id'] for x in evidence], 'document_ids': [x['id'] for x in documents],
                    'evidence_references': refs, 'evidence_excerpts': excerpts, 'findings': findings,
                    'police_review_status': police_reviews,
                    'assessment_version': 'four-agents-v1', 'agents': agents['agents'], 'policy_link_verified': bool(confirmed),
                    'policy_confirmation_id': expected_id,
                    'source_fingerprint': claim_source_fingerprint(conn, claim_id),
                    'rule_reason': reason, 'certainty_note': 'Subjective model estimate; not calibrated.'}
        missing = (['The confirmed policy wording is synthetic test material; exclusions and other terms have not been supplied.'] if confirmed and confirmed['wording']['is_test'] else
                   ['Policy exclusions and other terms require human review.'] if confirmed else
                   ['A structured claimant vehicle and confirmed claim-to-policy link are required to evaluate coverage.'])
        missing.extend(agents['missing_information'])
        if agents['agents']['claim_assessment']['flags']:
            missing.append('Review the reported fraud, injury, or total-loss indicators; they are not determinations.')
        missing = list(dict.fromkeys(missing))
        if any(item['status'] != 'approved' for item in police_reviews):
            missing.append('A designated reviewer must review and approve every police report; unlinked police documents must first be linked to a police report.')
        if not claim.get('claimant_birthday'):
            missing.append('Claimant birthday is missing.')
        assessment = conn.execute('''INSERT INTO claims.claim_assessment
            (claim_id, recommendation, certainty_score, explanation, information_considered,
             supporting_evidence, conflicting_evidence, policy_provisions, missing_information,
             referral_reason, model_version, policy_version)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, assessed_at''',
            (claim_id, recommendation, agents['certainty_score'], explanation, Jsonb(snapshot),
             Jsonb([]), Jsonb([]),
             Jsonb(['claim-eligibility-v1']), Jsonb(missing),
             reason if recommendation == 'refer_for_human_review' else None, agents['agents']['decision_draft']['model_version'], 'eligibility-v1')).fetchone()
        conn.commit()
        return {'id': assessment['id'], 'claim_id': claim_id, 'recommendation': recommendation,
                'certainty_score': agents['certainty_score'], 'certainty_note': 'Subjective model estimate; not calibrated.',
                'explanation': explanation, 'rule_reason': reason,
                'supporting_evidence': [], 'conflicting_evidence': [],
                'missing_information': missing, 'evidence_references': refs,
                'evidence_excerpts': excerpts, 'findings': [{**finding, 'verified': True} for finding in findings], 'police_review_status': police_reviews, 'assessment_version': 'four-agents-v1', 'agents': agents['agents'],
                'policy_link_verified': bool(confirmed),
                'assessed_at': assessment['assessed_at'].isoformat()}
