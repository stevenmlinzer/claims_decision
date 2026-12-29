"""Create private, per-claim mock files from a consistent golden snapshot."""
import argparse
import json
from pathlib import Path


def normalize(value):
    return value.strip().lower() if isinstance(value, str) else ''


def prepare(source, target):
    data = {name: json.loads((source / f'{name}.json').read_text(encoding='utf-8'))
            for name in ('claims', 'documents', 'policies')}
    claims = data['claims']['claims']
    documents = data['documents']['documents']
    policies = data['policies']['policies']
    if target.exists() or target.is_symlink():
        raise FileExistsError('Destination already exists')
    # Validate every record before making a destination or writing any data.
    for key, entry in claims.items():
        if not key.isascii() or not key.isdecimal() or str(int(key)) != key or int(key) <= 0:
            raise ValueError('Invalid claim number')
        cid = int(key)
        claim = entry['claim']
        if claim.get('id') != cid:
            raise ValueError('Claim ownership mismatch')
        if any(item.get('claim_id') != cid for field in ('evidence', 'damage') for item in entry.get(field, [])):
            raise ValueError('Claim source ownership mismatch')
        if any(doc.get('claim_id') != cid for doc in documents.get(key, [])):
            raise ValueError('Document ownership mismatch')
        for member in entry['matching_members']:
            if not (normalize(member.get('first_name')) == normalize(claim.get('claimant_first_name')) != ''
                    and normalize(member.get('last_name')) == normalize(claim.get('claimant_last_name')) != ''
                    and member.get('birthday') == claim.get('claimant_birthday') and member.get('birthday')):
                raise ValueError('Claimant member mismatch')
            member_id = member['id']
            if type(member_id) is not int:
                raise ValueError('Invalid member number')
            if any(policy.get('mem_id') != member_id for policy in policies.get(str(member_id), [])):
                raise ValueError('Policy ownership mismatch')
    target.mkdir(mode=0o700)
    for service in ('claims', 'documents', 'policies'):
        (target / service).mkdir(mode=0o700)
    for key, entry in claims.items():
        member_policies = {str(member['id']): policies.get(str(member['id']), [])
                           for member in entry['matching_members']}
        for service, record in (('claims', entry), ('documents', documents.get(key, [])), ('policies', member_policies)):
            path = target / service / f'{key}.json'
            with path.open('x', encoding='utf-8') as output:
                json.dump(record, output, ensure_ascii=False)
            path.chmod(0o600)
    return len(claims)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path, help='New private destination')
    args = parser.parse_args()
    print('Prepared', prepare(args.source, args.target), 'claim datasets.')
