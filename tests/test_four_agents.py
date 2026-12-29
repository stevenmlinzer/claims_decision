"""Offline tests for ordered agents, policy retrieval, and citation validation."""
import json
import unittest
from types import SimpleNamespace

from four_agents import (AgentError, AssessmentOutput, Citation, CoverageOutput,
                         DraftOutput, IntakeOutput, RiskFlag, SourcedFinding,
                         retrieve_policy_chunks, run_four_agents)


class FakeResponses:
    def __init__(self, forge_role=None):
        self.calls=[]
        self.forge_role=forge_role

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        schema=kwargs['text_format']
        fact=SourcedFinding(finding='The claimant reports a collision.',
                            sources=[Citation(source_id='evidence:11',quote='a collision')])
        if schema is IntakeOutput:
            output=IntakeOutput(findings=[fact],missing_information=[])
        elif schema is CoverageOutput:
            citation=(Citation(source_id='evidence:11',quote='a collision') if self.forge_role=='coverage_wrong_source'
                      else Citation(source_id='policy:5',quote='Collision coverage is subject to the deductible.'))
            output=CoverageOutput(findings=[SourcedFinding(finding='The policy states a deductible.',sources=[citation])],missing_information=[])
        elif schema is AssessmentOutput:
            source='document:999' if self.forge_role=='risk' else 'evidence:11'
            output=AssessmentOutput(flags=[RiskFlag(category='injury',finding='An injury is reported.',
                                                  sources=[Citation(source_id=source,quote='a collision')])],missing_information=[])
        elif schema is DraftOutput:
            rationale = SourcedFinding(finding='Uncited recommendation.',sources=[]) if self.forge_role=='draft_uncited' else fact
            output=DraftOutput(rationale=rationale,findings=[],certainty_score=61,missing_information=[])
        else:
            raise AssertionError('Unexpected role schema')
        return SimpleNamespace(status='completed',output_parsed=output,model='fake-test')


class FourAgentTests(unittest.TestCase):
    def setUp(self):
        self.sources={'evidence:11':'The statement describes a collision.',
                      'document:12':'The claimant supplied a document.',
                      'policy:5':'Collision coverage is subject to the deductible.\n\nExclusions have not been supplied.'}
        self.policy={'id':5,'content':self.sources['policy:5'],'version_label':'test-v1'}

    def run_agents(self, policy=None, fake=None):
        fake=fake or FakeResponses()
        result=run_four_agents(SimpleNamespace(responses=fake),'fake-model',1,{},self.sources,
                               policy,'Human makes final decision.','refer_for_human_review','Human review is required.')
        return result,fake

    def test_runs_four_roles_in_order_with_confirmed_policy(self):
        result,fake=self.run_agents(self.policy)
        self.assertEqual([call['text_format'] for call in fake.calls],
                         [IntakeOutput,CoverageOutput,AssessmentOutput,DraftOutput])
        self.assertEqual(result['agents']['claim_assessment']['flags'][0]['category'],'injury')
        self.assertEqual(result['certainty_score'],61)
        self.assertEqual(result['agents']['coverage_check']['retrieved_clauses'][0]['source_id'],'policy:5')
        self.assertNotIn('policy:999',json.dumps(fake.calls,default=str))

    def test_missing_confirmed_policy_cannot_search_another_policy(self):
        result,fake=self.run_agents()
        self.assertEqual([call['text_format'] for call in fake.calls],[IntakeOutput,AssessmentOutput,DraftOutput])
        self.assertEqual(result['agents']['coverage_check']['status'],'missing_confirmed_policy')
        self.assertTrue(result['missing_information'])
        self.assertNotIn('policy:5',json.dumps(fake.calls,default=str))

    def test_flags_turn_a_favorable_recommendation_into_review(self):
        fake=FakeResponses()
        result=run_four_agents(SimpleNamespace(responses=fake),'fake-model',1,{},self.sources,
                               self.policy,'Human makes final decision.','cover','Coverage may apply.')
        self.assertEqual(result['recommendation'],'refer_for_human_review')
        draft_payload=json.loads(fake.calls[-1]['input'][1]['content'])
        self.assertEqual(draft_payload['fixed_recommendation'],'refer_for_human_review')

    def test_existing_eligibility_refusal_is_not_changed_by_risk_flags(self):
        fake=FakeResponses()
        result=run_four_agents(SimpleNamespace(responses=fake),'fake-model',1,{},self.sources,
                               self.policy,'Human makes final decision.','do_not_cover','Required eligibility is missing.')
        self.assertEqual(result['recommendation'],'do_not_cover')

    def test_fraud_and_total_loss_are_review_indicators(self):
        from four_agents import validate_items
        flags=[RiskFlag(category=category, finding='An indicator requires review.',
                        sources=[Citation(source_id='evidence:11',quote='a collision')])
               for category in ('fraud_indicator','total_loss','injury')]
        checked=validate_items(flags,self.sources)
        self.assertEqual([item['category'] for item in checked], ['fraud_indicator','total_loss','injury'])

    def test_coverage_cannot_cite_a_claim_in_place_of_a_policy_clause(self):
        with self.assertRaises(AgentError): self.run_agents(self.policy,FakeResponses(forge_role='coverage_wrong_source'))

    def test_draft_rationale_requires_a_source(self):
        with self.assertRaises(AgentError): self.run_agents(self.policy,FakeResponses(forge_role='draft_uncited'))

    def test_rejects_a_risk_flag_from_another_claim(self):
        with self.assertRaises(AgentError): self.run_agents(self.policy,FakeResponses(forge_role='risk'))

    def test_retrieval_preserves_exact_offsets_and_is_bounded(self):
        policy={'id':9,'content':'Intro.\n\nCollision coverage applies.\n\nDeductible is specified.'}
        chunks=retrieve_policy_chunks(policy,'collision',limit=2,chunk_size=1800)
        self.assertEqual(len(chunks),2)
        self.assertTrue(any('Collision' in chunk['text'] for chunk in chunks))
        for chunk in chunks:
            self.assertEqual(policy['content'][chunk['start']:chunk['end']],chunk['text'])
            self.assertEqual(chunk['source_id'],'policy:9')

    def test_partial_retrieval_is_disclosed_to_the_reviewer(self):
        policy={'id':5,'content':self.policy['content'] + ''.join('\n\nOther policy paragraph ' + str(i) for i in range(10))}
        result,_=self.run_agents(policy)
        self.assertTrue(any('Only selected passages' in item for item in result['missing_information']))

    def test_refuses_a_quote_outside_retrieved_passages(self):
        from four_agents import validate_items
        finding=SourcedFinding(finding='Unseen clause',sources=[Citation(source_id='policy:5',quote='Exclusions have not been supplied.')])
        chunks=[{'source_id':'policy:5','text':'Collision coverage is subject to the deductible.'}]
        with self.assertRaises(AgentError): validate_items([finding],self.sources,chunks)

if __name__=='__main__': unittest.main()
