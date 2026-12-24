"""Read-only, reviewer-facing patterns from historical human decisions.

Suggestions are deterministic prompts for human investigation, not policy changes.
"""
from collections import Counter, defaultdict
from datetime import timezone


def summarize_decisions(rows):
    all_count = len(rows)
    stale = sum(not item['current'] for item in rows)
    valid = [item for item in rows if item['current']]
    recommendation_counts = Counter(item['recommendation'] for item in valid)
    human_counts = Counter(item['decision'] for item in valid)
    missing_reason = sum(not (item['note'] or '').strip() for item in valid)
    comparable = [item for item in valid if item['recommendation'] in ('cover', 'do_not_cover')]
    agreements = sum(item['recommendation'] == item['decision'] for item in comparable)
    disagreements = [item for item in comparable if item['recommendation'] != item['decision']]
    referrals = [item for item in valid if item['recommendation'] == 'refer_for_human_review']
    referral_outcomes = Counter(item['decision'] for item in referrals)
    bands = []
    for label, lower, upper in [('0–<50', 0, 50), ('50–<80', 50, 80), ('80–100', 80, 101)]:
        group = [item for item in comparable if lower <= float(item['certainty_score']) < upper]
        bands.append({'label': label, 'count': len(group),
                      'agreements': sum(item['recommendation'] == item['decision'] for item in group)})
    months = defaultdict(lambda: {'count': 0, 'referrals': 0, 'comparable': 0, 'disagreements': 0})
    for item in valid:
        bucket = months[item['decided_at'].astimezone(timezone.utc).strftime('%Y-%m')]
        bucket['count'] += 1
        if item['recommendation'] == 'refer_for_human_review':
            bucket['referrals'] += 1
        elif item['recommendation'] in ('cover', 'do_not_cover'):
            bucket['comparable'] += 1
            if item['recommendation'] != item['decision']:
                bucket['disagreements'] += 1
    months = [{'month': month, **counts} for month, counts in sorted(months.items(), reverse=True)]
    versions = Counter((item['model_version'] or 'Not recorded', item['policy_version'] or 'Not recorded') for item in valid)
    vehicle_gap = sum(item['recommendation'] == 'refer_for_human_review' and
                      'structured vehicle identifier' in ((item.get('rule_reason') or '').lower()) for item in valid)
    proposals = []
    if vehicle_gap:
        proposals.append(f'{vehicle_gap} referred claim(s) cite the missing vehicle-to-policy link. Consider prioritizing a verified claim-to-vehicle and policy link; keep human review until it is established.')
    if disagreements:
        proposals.append(f'{len(disagreements)} comparable claim(s) differ from the human decision. Review their reasons and sources before proposing a change to decision rules.')
    if referrals:
        proposals.append(f'Review the reasons for {len(referrals)} referred claim(s) to identify recurring information gaps. A referral is not an incorrect coverage prediction.')
    if missing_reason:
        proposals.append(f'{missing_reason} earlier decision(s) lack a recorded reason. Review those records before drawing conclusions from decision explanations.')
    if not proposals:
        proposals.append('No patterns are ready for review yet. Record human decisions and revisit this page as the sample grows.')
    attention = [item for item in valid if item['recommendation'] == 'refer_for_human_review' or
                 (item['recommendation'] in ('cover', 'do_not_cover') and item['recommendation'] != item['decision'])][:25]
    return {'all_count': all_count, 'current_count': len(valid), 'stale_count': stale, 'missing_reason': missing_reason,
            'recommendation_counts': recommendation_counts, 'human_counts': human_counts,
            'comparable_count': len(comparable), 'agreement_count': agreements,
            'disagreement_count': len(disagreements), 'referral_count': len(referrals),
            'referral_outcomes': referral_outcomes, 'bands': bands, 'months': months,
            'versions': [{'model': k[0], 'policy': k[1], 'count': n} for k, n in sorted(versions.items())],
            'proposals': proposals, 'attention': attention}
