import unittest
from unittest.mock import patch
from police_review import can_evaluate, can_review


class EvaluatorPermissionsTests(unittest.TestCase):
    def test_groups_are_independent_and_additive(self):
        evaluator={'user':{'sub':'x','groups':['claim-evaluators']}}
        reviewer={'user':{'sub':'x','groups':['police-investigation-reviewers']}}
        both={'user':{'sub':'x','groups':['claim-evaluators','police-investigation-reviewers']}}
        with patch.dict('os.environ', {'EVALUATOR_GROUP':'claim-evaluators','POLICE_REVIEWER_GROUP':'police-investigation-reviewers'}):
            self.assertEqual((can_evaluate(evaluator),can_review(evaluator)),(True,False))
            self.assertEqual((can_evaluate(reviewer),can_review(reviewer)),(False,True))
            self.assertEqual((can_evaluate(both),can_review(both)),(True,True))
            for session in ({}, {'user':{'groups':['claim-evaluators']}}, {'user':{'sub':'x','groups':'claim-evaluators'}}):
                self.assertFalse(can_evaluate(session))

    def test_misconfigured_or_blank_evaluator_group_fails_closed(self):
        user={'user':{'sub':'x','groups':['police-investigation-reviewers']}}
        for group in ('','police-investigation-reviewers'):
            with self.subTest(group=group), patch.dict('os.environ', {'EVALUATOR_GROUP':group,'POLICE_REVIEWER_GROUP':'police-investigation-reviewers'}):
                self.assertFalse(can_evaluate(user))
                self.assertTrue(can_review(user))

if __name__=='__main__':
    unittest.main()
