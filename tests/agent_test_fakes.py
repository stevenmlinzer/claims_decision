"""Offline fake structured responses for the four-agent integration tests."""
from types import SimpleNamespace
from four_agents import AssessmentOutput, CoverageOutput, DraftOutput, IntakeOutput, SourcedFinding


def fake_agent_response(schema, finding, model='fixture-model'):
    fact = SourcedFinding.model_validate(finding.model_dump())
    is_policy = any(source.source_id.startswith('policy:') for source in fact.sources)
    if schema is IntakeOutput:
        output = IntakeOutput(findings=[] if is_policy else [fact], missing_information=[])
    elif schema is CoverageOutput:
        output = CoverageOutput(findings=[fact] if is_policy else [], missing_information=[])
    elif schema is AssessmentOutput:
        output = AssessmentOutput(flags=[], missing_information=[])
    elif schema is DraftOutput:
        output = DraftOutput(rationale=fact, findings=[], certainty_score=50, missing_information=[])
    else:
        raise AssertionError('Unexpected agent response schema')
    return SimpleNamespace(status='completed', model=model, output_parsed=output)
