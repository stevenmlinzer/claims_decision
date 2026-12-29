"""Exercise the first-decision endpoint without a database or model call."""
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

os.environ.update(AUTH_SESSION_SECRET='x'*32, COGNITO_CLIENT_ID='test', COGNITO_CLIENT_SECRET='test',
                  COGNITO_ISSUER='https://example.invalid', COGNITO_DOMAIN='https://example.invalid',
                  FIRST_DECISION_ENABLED='true')
import first_decision
import main


class EndpointActivityTest(unittest.TestCase):
    def test_success_logs_assessment_and_workflow(self):
        output = io.StringIO()
        with patch.object(first_decision, 'assess_claim', return_value={'id': 9, 'recommendation': 'refer_for_human_review'}), contextlib.redirect_stdout(output):
            main.run_first_decision(42)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([x['event'] for x in events], ['workflow.started', 'assessment.saved', 'workflow.completed'])
        self.assertEqual(events[1]['assessment_id'], 9)
        self.assertEqual(len({x['operation_id'] for x in events}), 1)

    def test_rejection_logs_type_not_private_error(self):
        output = io.StringIO()
        with patch.object(first_decision, 'assess_claim', side_effect=first_decision.AssessmentError('private evidence')), contextlib.redirect_stdout(output):
            with self.assertRaises(main.HTTPException):
                main.run_first_decision(42)
        self.assertNotIn('private evidence', output.getvalue())
        self.assertIn('workflow.failed', output.getvalue())

if __name__ == '__main__':
    unittest.main()
