"""Offline HTTP tests for claim, document and policy journal records."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


class MockJournalTest(unittest.TestCase):
    def request(self, service, dataset, path):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / 'data'
            data.mkdir()
            if service == 'claims':
                rows = dataset['claims']
            elif service == 'documents':
                rows = dataset['documents']
            else:
                rows = {claim_id: {str(member_id): dataset['policies'].get(str(member_id), [])
                                   for member_id in member_ids}
                        for claim_id, member_ids in dataset.get('claim_members', {}).items()}
            for claim_id, payload in rows.items():
                (data / f'{claim_id}.json').write_text(json.dumps(payload))
            os.environ['MOCK_SERVICE'] = service
            os.environ['MOCK_DATA_DIR'] = str(data)
            spec = importlib.util.spec_from_file_location('mock_under_test', ROOT / 'mock_service.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            # Logging tests isolate formatting; the integration suite tests real authorization.
            module.authorize_read = lambda *args: True
            server = module.ThreadingHTTPServer(('127.0.0.1', 0), module.Handler)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            captured = io.StringIO()
            try:
                with contextlib.redirect_stdout(captured):
                    try:
                        with urlopen(f'http://127.0.0.1:{server.server_port}{path}', timeout=3) as response:
                            status = response.status
                            response.read()
                    except HTTPError as exc:
                        status = exc.code
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=3)
            lines = captured.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            return status, json.loads(lines[0]), captured.getvalue()

    def test_claim_names_and_incident_fields_without_other_private_fields(self):
        claim = {'id': 8, 'claimant_first_name': 'Pia', 'claimant_last_name': 'Example',
                 'plaintiff_first_name': None, 'plaintiff_last_name': None,
                 'incident_datetime': '2026-01-02 09:00:00', 'incident_city': 'Test City',
                 'incident_state': 'CA', 'claimant_birthday': 'PRIVATE_BIRTHDAY',
                 'incident_address': 'PRIVATE_ADDRESS'}
        status, event, raw = self.request('claims', {'claims': {'8': {'claim': claim}}}, '/claims/8')
        self.assertEqual(status, 200)
        self.assertEqual(event['event'], 'mock.claim.request')
        self.assertEqual(event['claim_id'], 8)
        self.assertEqual(event['claimant_first_name'], 'Pia')
        self.assertEqual(event['claimant_last_name'], 'Example')
        self.assertIsNone(event['plaintiff_first_name'])
        self.assertEqual(event['incident_city'], 'Test City')
        self.assertNotIn('PRIVATE_BIRTHDAY', raw)
        self.assertNotIn('PRIVATE_ADDRESS', raw)

    def test_unknown_claim_logs_requested_number_and_status(self):
        status, event, _ = self.request('claims', {'claims': {}}, '/claims/8765')
        self.assertEqual((status, event['claim_id'], event['status']), (404, 8765, 404))
        self.assertNotIn('claimant_first_name', event)

    def test_document_names_and_empty_result_without_document_content(self):
        docs = [{'id': 1, 'claim_id': 8, 'file_name': 'police report.pdf', 'file_content': 'PRIVATE_CONTENT'},
                {'id': 2, 'claim_id': 8, 'file_name': 'invoice\nsecond.pdf', 'file_content': 'PRIVATE_CONTENT'}]
        status, event, raw = self.request('documents', {'documents': {'8': docs}}, '/claims/8/documents')
        self.assertEqual(status, 200)
        self.assertEqual(event['event'], 'mock.documents.response')
        self.assertEqual(event['claim_id'], 8)
        self.assertEqual(event['document_count'], 2)
        self.assertEqual(event['document_names'], [d['file_name'] for d in docs])
        self.assertNotIn('PRIVATE_CONTENT', raw)
        status, event, _ = self.request('documents', {'documents': {'987': []}}, '/claims/987/documents')
        self.assertEqual((status, event['claim_id'], event['document_names']), (200, 987, []))

    def test_policy_labels_include_claim_and_member(self):
        policies = [{'id': 34, 'mem_id': 9, 'car_year': 2018, 'car_make': 'Example', 'car_model': 'Coupe'},
                    {'id': 35, 'mem_id': 9, 'policy_name': 'Named test policy'}]
        status, event, _ = self.request('policies', {'policies': {'9': policies}, 'claim_members': {'8': [9]}}, '/claims/8/members/9')
        self.assertEqual(status, 200)
        self.assertEqual(event['event'], 'mock.policies.response')
        self.assertEqual((event['claim_id'], event['member_id'], event['policy_count']), (8, 9, 2))
        self.assertEqual(event['policies'][0], {'policy_id': 34, 'policy_label': 'Policy #34 (2018 Example Coupe)', 'label_source': 'vehicle_and_id'})
        self.assertEqual(event['policies'][1]['policy_label'], 'Named test policy')
        self.assertEqual(event['policies'][1]['label_source'], 'policy_name')

    def test_wrong_member_for_claim_is_denied_without_policy_data(self):
        dataset = {'policies': {'20': [{'id': 222, 'mem_id': 20, 'policy_name': 'OTHER_POLICY'}]},
                   'claim_members': {'1': [10], '2': [20]}}
        status, event, raw = self.request('policies', dataset, '/claims/1/members/20')
        self.assertEqual(status, 403)
        self.assertEqual(event['claim_id'], 1)
        self.assertNotIn('OTHER_POLICY', raw)
        self.assertNotIn('policies', event)

    def test_wrong_claim_document_is_denied_without_its_name(self):
        dataset = {'documents': {'1': [{'id': 22, 'claim_id': 2, 'file_name': 'OTHER_DOCUMENT'}]}}
        status, event, raw = self.request('documents', dataset, '/claims/1/documents')
        self.assertEqual(status, 403)
        self.assertNotIn('OTHER_DOCUMENT', raw)
        self.assertNotIn('document_names', event)

    def test_wrong_claim_evidence_is_denied_without_claimant_name(self):
        dataset = {'claims': {'1': {'claim': {'id': 1, 'claimant_first_name': 'PRIVATE_NAME'},
                                    'matching_members': [], 'evidence': [{'claim_id': 2}], 'damage': []}}}
        status, event, raw = self.request('claims', dataset, '/claims/1')
        self.assertEqual(status, 403)
        self.assertNotIn('PRIVATE_NAME', raw)
        self.assertNotIn('claimant_first_name', event)

    def test_old_policy_route_does_not_return_unscoped_policies(self):
        status, event, _ = self.request('policies', {'policies': {'9': [{'id': 1}]}}, '/members/9')
        self.assertEqual(status, 404)
        self.assertNotIn('policies', event)

if __name__ == '__main__':
    unittest.main()
