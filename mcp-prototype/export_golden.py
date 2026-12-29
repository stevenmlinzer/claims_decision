"""Export only registered golden claims to three separate local mock datasets.

Use a read-only PostgreSQL account. Exports can contain personal details from
matching member records and should be handled as sensitive test data.
"""
import argparse
import base64
import json
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def serialize(value):
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    if isinstance(value, bytes):
        return {'encoding': 'base64', 'data': base64.b64encode(value).decode('ascii')}
    raise TypeError(f'Unsupported value type: {type(value).__name__}')


def export(conn):
    claims, documents, policies = {}, {}, {}
    rows = conn.execute('''SELECT c.* FROM claims.claim c
        JOIN test_fixtures.golden_claims g ON g.claim_id = c.id ORDER BY c.id''').fetchall()
    for claim in rows:
        key = str(claim['id'])
        members = conn.execute('''SELECT * FROM claims.member
            WHERE lower(trim(first_name)) = lower(trim(%s))
            AND lower(trim(last_name)) = lower(trim(%s)) AND birthday = %s ORDER BY id''',
            (claim['claimant_first_name'], claim['claimant_last_name'], claim['claimant_birthday'])).fetchall()
        claims[key] = {'claim': claim, 'matching_members': members,
                       'evidence': conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id = %s ORDER BY id', (claim['id'],)).fetchall(),
                       'damage': conn.execute('SELECT * FROM claims.claim_damage WHERE claim_id = %s ORDER BY id', (claim['id'],)).fetchall()}
        documents[key] = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id = %s ORDER BY id', (claim['id'],)).fetchall()
        for member in members:
            member_key = str(member['id'])
            if member_key not in policies:
                policies[member_key] = conn.execute('SELECT * FROM claims.mem_policy WHERE mem_id = %s ORDER BY id', (member['id'],)).fetchall()
    claim_members = {claim_id: [member['id'] for member in data['matching_members']] for claim_id, data in claims.items()}
    return {'claims': {'claims': claims}, 'documents': {'documents': documents}, 'policies': {'policies': policies, 'claim_members': claim_members}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_directory', type=Path, help='New directory for private mock data')
    args = parser.parse_args()
    # No writes to the source database; all three datasets use the same snapshot.
    with psycopg.connect(connect_timeout=5, row_factory=dict_row,
                         options='-c default_transaction_read_only=on') as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        datasets = export(conn)
    # Refuse to overwrite prior exports. Limit local access even with a permissive umask.
    args.output_directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name, data in datasets.items():
        path = args.output_directory / f'{name}.json'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump(data, output, default=serialize, ensure_ascii=False)


if __name__ == '__main__':
    main()
