"""Offline checks; no OpenAI call or database writes."""
import unittest
from first_decision import (AssessmentError, EvidenceExcerpt, _prepare_documents,
                            Finding, check_saved_findings, determine_recommendation,
                            validate_evidence_excerpts, validate_findings)


class FirstDecisionTests(unittest.TestCase):
    def test_no_matching_member_is_flagged(self):
        recommendation, _ = determine_recommendation({}, [])
        self.assertEqual(recommendation, 'do_not_cover')

    def test_member_without_claim_vehicle_is_referred(self):
        recommendation, reason = determine_recommendation({}, [{'id': 1}])
        self.assertEqual(recommendation, 'refer_for_human_review')
        self.assertIn('vehicle', reason)

    def test_confirmed_policy_missing_dates_is_flagged(self):
        recommendation, reason = determine_recommendation({}, [{'id':1}], {'status':'confirmed','policy':{'start_date':None,'end_date':None}})
        self.assertEqual(recommendation, 'do_not_cover')
        self.assertIn('missing', reason)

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

    def test_every_finding_requires_a_claim_owned_exact_quote(self):
        evidence = [{'id': 1, 'evidence_description': 'The car did not stop.'}]
        valid = Finding(finding='The witness says the car continued.', sources=[EvidenceExcerpt(source_id='evidence:1', quote='did not stop')])
        self.assertEqual(validate_findings([valid], evidence, [])[0]['sources'][0]['quote'], 'did not stop')
        for finding in (
            Finding(finding='Unattributed', sources=[]),
            Finding(finding='Other claim', sources=[EvidenceExcerpt(source_id='evidence:2', quote='did not stop')]),
            Finding(finding='Unsupported text', sources=[EvidenceExcerpt(source_id='evidence:1', quote='did stop')]),
            Finding(finding='Unlinked policy', sources=[EvidenceExcerpt(source_id='policy:1', quote='did not stop')]),
        ):
            with self.subTest(finding=finding.finding), self.assertRaises(AssessmentError):
                validate_findings([finding], evidence, [])

    def test_saved_quote_is_checked_against_current_claim_sources(self):
        finding = {'finding':'The witness says the car continued.', 'sources':[{'source_id':'evidence:1','quote':'did not stop'}]}
        self.assertTrue(check_saved_findings([finding], [{'id':1,'evidence_description':'did not stop'}], [])[0]['verified'])
        changed = check_saved_findings([finding], [{'id':1,'evidence_description':'stopped'}], [])[0]
        self.assertFalse(changed['verified'])
        self.assertEqual(changed['sources'], [])
        self.assertFalse(check_saved_findings([finding], [], [])[0]['verified'])

    def test_document_quotes_require_the_correct_claim_document(self):
        documents = [{'id': 7, 'text': 'Police observed a damaged bumper.'}]
        valid = Finding(finding='The report mentions bumper damage.', sources=[EvidenceExcerpt(source_id='document:7', quote='damaged bumper')])
        self.assertEqual(validate_findings([valid], [], documents)[0]['sources'][0]['source_id'], 'document:7')
        other_claim = Finding(finding='Another document', sources=[EvidenceExcerpt(source_id='document:8', quote='damaged bumper')])
        with self.assertRaises(AssessmentError):
            validate_findings([other_claim], [], documents)
        saved = {'finding': valid.finding, 'sources': [source.model_dump() for source in valid.sources]}
        live_docs = [{'id': 7, 'content_type': 'text/plain', 'file_content': b'Police observed a damaged bumper.'}]
        self.assertTrue(check_saved_findings([saved], [], live_docs)[0]['verified'])
        live_docs[0]['file_content'] = b'No damage observed.'
        self.assertFalse(check_saved_findings([saved], [], live_docs)[0]['verified'])

    def test_unsupported_or_invalid_document_is_not_ignored(self):
        for doc in ({'id': 1, 'content_type': 'application/pdf', 'file_content': b'%PDF'},
                    {'id': 2, 'content_type': 'text/plain', 'file_content': b'\xff'}):
            with self.subTest(doc_id=doc['id']), self.assertRaises(AssessmentError):
                _prepare_documents([doc])

if __name__ == '__main__':
    unittest.main()
