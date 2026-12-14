"""Validate the synthetic date scenarios against an isolated test database."""
import json
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import psycopg
from coverage_dates import check_coverage_dates

if os.environ.get('PGHOST') != 'claim-date-test-db' or os.environ.get('ALLOW_ISOLATED_DATE_TEST') != 'true':
    raise RuntimeError('This check must run against the isolated fixture database')
with open('/seed/date-golden-expectations.json', encoding='utf-8') as handle:
    expected = json.load(handle)
zone = ZoneInfo(expected['timezone'])

def quality(local):
    instants = set()
    for fold in (0, 1):
        candidate = local.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if candidate.astimezone(zone).replace(tzinfo=None) == local:
            instants.add(candidate)
    return {0: 'nonexistent', 1: 'unique', 2: 'ambiguous'}[len(instants)]

with psycopg.connect() as conn, conn.cursor() as cur:
    for scenario, expectation in expected['scenarios'].items():
        cur.execute('''
            SELECT c.id, c.incident_datetime, p.start_date, p.end_date, m.id,
                   (SELECT count(*) FROM claims.claim_evidence e WHERE e.claim_id=c.id),
                   (SELECT count(*) FROM claims.claim_document d WHERE d.claim_id=c.id),
                   p.car_make, p.car_model, p.car_year
            FROM test_fixtures.golden_claims f
            JOIN claims.claim c ON c.id=f.claim_id
            JOIN claims.member m ON m.first_name=c.claimant_first_name
                 AND m.last_name=c.claimant_last_name AND m.birthday=c.claimant_birthday
            JOIN claims.mem_policy p ON p.mem_id=m.id
            WHERE f.scenario=%s
        ''', (scenario,))
        rows = cur.fetchall()
        assert len(rows) == 1, (scenario, len(rows))
        claim_id, incident, start, end, member_id, evidence, documents, make, model, year = rows[0]
        assert member_id == expectation['member_id'], scenario
        assert (evidence, documents) == (3, 4), scenario
        assert (make, model, year) == ('Honda', 'Civic', 2020), scenario
        result = check_coverage_dates(start.date() if start else None, end.date() if end else None, incident.date())
        assert result.value == expectation['expected_date_result'], (scenario, result)
        if 'source_utc' in expectation:
            source = datetime.fromisoformat(expectation['source_utc'].replace('Z', '+00:00'))
            assert source.astimezone(zone).replace(tzinfo=None) == incident, scenario
        if 'local_time_quality' in expectation:
            assert quality(incident) == expectation['local_time_quality'], scenario
    print(f"Verified {len(expected['scenarios'])} scenarios, source-time conversions, DST anomalies, and evidence counts.")
