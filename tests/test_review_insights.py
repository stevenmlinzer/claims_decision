import unittest
from datetime import datetime, timezone
from review_insights import summarize_decisions


def row(recommendation, decision, score, *, current=True, note='Reviewed', reason=''):
    return {'recommendation':recommendation, 'decision':decision, 'certainty_score':score, 'current':current,
            'note':note, 'rule_reason':reason, 'decided_at':datetime(2026,1,2,tzinfo=timezone.utc),
            'model_version':'model-a', 'policy_version':'policy-a', 'claim_id':1}


class ReviewInsightsTests(unittest.TestCase):
    def test_referrals_are_not_counted_as_wrong_coverage_predictions(self):
        result=summarize_decisions([row('cover','cover',100),row('cover','do_not_cover',90),
                                   row('refer_for_human_review','cover',99),row('do_not_cover','cover',50,current=False)])
        self.assertEqual((result['all_count'],result['current_count'],result['stale_count']),(4,3,1))
        self.assertEqual((result['comparable_count'],result['agreement_count'],result['disagreement_count']),(2,1,1))
        self.assertEqual(result['referral_count'],1)
        self.assertEqual(result['referral_outcomes']['cover'],1)
        self.assertEqual(result['bands'][2]['count'],2)

    def test_fractional_scores_are_not_lost_at_boundaries(self):
        result=summarize_decisions([row('cover','cover',x) for x in (0,49.99,50,79.99,80,100)])
        self.assertEqual([band['count'] for band in result['bands']],[2,2,2])

    def test_old_empty_reasons_and_proposals_are_explicit(self):
        result=summarize_decisions([row('refer_for_human_review','cover',50,note='  ',
            reason='The claim does not contain a structured vehicle identifier or a confirmed link')])
        self.assertEqual(result['missing_reason'],1)
        self.assertTrue(any('vehicle-to-policy link' in proposal for proposal in result['proposals']))
        self.assertTrue(any('lack a recorded reason' in proposal for proposal in result['proposals']))

if __name__=='__main__':
    unittest.main()
