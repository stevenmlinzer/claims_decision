"""Offline checks; no OpenAI call or database writes."""
import unittest
from first_decision import (AssessmentError, EvidenceExcerpt, _prepare_documents,
                            determine_recommendation, validate_evidence_excerpts)


class FirstDecisionTests(unittest.TestCase):
    def test_no_matching_member_is_flagged(self):
        recommendation, _ = determine_recommendation({}, [])
        self.assertEqual(recommendation, 'do_not_cover')

    def test_member_without_claim_vehicle_is_referred(self):
        recommendation, reason = determine_recommendation({}, [{'id': 1}])
        self.assertEqual(recommendation, 'refer_for_human_review')
        self.assertIn('vehicle', reason)

    def test_quotes_must_match_source_belonging_to_claim(self):
        evidence = [{'id': 1, 'evidence_description': 'The car did not stop.'}]
        valid = EvidenceExcerpt(source_id='evidence:1', quote='did not stop')
        self.assertEqual(validate_evidence_excerpts([valid], evidence, [])[0]['quote'], 'did not stop')
        for invalid in (EvidenceExcerpt(source_id='evidence:2', quote='did not stop'),
                        EvidenceExcerpt(source_id='evidence:1', quote='Coverage is confirmed')):
            with self.subTest(source=invalid.source_id, quote=invalid.quote), self.assertRaises(AssessmentError):
                validate_evidence_excerpts([invalid], evidence, [])

    def test_utf8_document_is_read(self):
        doc = {'id': 1, 'content_type': 'text/plain', 'file_content': b'test'}
        self.assertEqual(_prepare_documents([doc])[0]['text'], 'test')

    def test_unsupported_or_invalid_document_is_not_ignored(self):
        for doc in ({'id': 1, 'content_type': 'application/pdf', 'file_content': b'%PDF'},
                    {'id': 2, 'content_type': 'text/plain', 'file_content': b'\xff'}):
            with self.subTest(doc_id=doc['id']), self.assertRaises(AssessmentError):
                _prepare_documents([doc])

if __name__ == '__main__':
    unittest.main()
