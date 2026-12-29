import contextlib
import io
import json
from types import SimpleNamespace
import unittest

from activity_log import call_model, workflow


class ActivityLogTest(unittest.TestCase):
    def test_workflow_and_model_events_do_not_include_content(self):
        secret = 'private statement and prompt'
        class Responses:
            def parse(self, **kwargs):
                return SimpleNamespace(usage=SimpleNamespace(input_tokens=10, output_tokens=4, total_tokens=14), text=secret)
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            with workflow('first_decision', 42):
                call_model(Responses(), 'first_decision', 42, model='test-model', input=secret)
        output = captured.getvalue()
        self.assertNotIn(secret, output)
        events = [json.loads(line) for line in output.splitlines()]
        self.assertEqual([x['event'] for x in events], ['workflow.started','model.request.started','model.request.completed','workflow.completed'])
        self.assertEqual(len({x['operation_id'] for x in events}), 1)
        self.assertEqual(events[2]['total_tokens'], 14)

    def test_error_message_is_not_logged(self):
        class Responses:
            def parse(self, **kwargs):
                raise ValueError('private source text')
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), self.assertRaises(ValueError):
            with workflow('first_decision', 42):
                call_model(Responses(), 'first_decision', 42, model='test-model')
        self.assertNotIn('private source text', captured.getvalue())
        self.assertIn('model.request.failed', captured.getvalue())
        self.assertIn('workflow.failed', captured.getvalue())

if __name__ == '__main__':
    unittest.main()
