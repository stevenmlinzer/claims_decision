"""Minimal workflow and model activity events; never log prompts or responses."""
import contextvars
from contextlib import contextmanager
import json
from time import monotonic
from uuid import uuid4

_current_operation = contextvars.ContextVar('claimdesk_operation', default=None)


def emit(event, **fields):
    operation_id = _current_operation.get()
    if operation_id:
        fields['operation_id'] = operation_id
    try:
        print(json.dumps({'event': event, **fields}, separators=(',', ':'), ensure_ascii=True), flush=True)
    except (OSError, TypeError, ValueError):
        pass  # Logging failure must not change an already-saved assessment.


@contextmanager
def workflow(name, claim_id):
    token = _current_operation.set(uuid4().hex)
    started = monotonic()
    emit('workflow.started', workflow=name, claim_id=claim_id)
    try:
        yield
    except Exception as exc:
        emit('workflow.failed', workflow=name, claim_id=claim_id,
             duration_ms=round((monotonic() - started) * 1000), error_type=type(exc).__name__)
        raise
    else:
        emit('workflow.completed', workflow=name, claim_id=claim_id,
             duration_ms=round((monotonic() - started) * 1000))
    finally:
        _current_operation.reset(token)


def call_model(responses, workflow_name, claim_id, **kwargs):
    started = monotonic()
    model = str(kwargs.get('model', ''))[:120]
    emit('model.request.started', workflow=workflow_name, claim_id=claim_id, model=model)
    try:
        response = responses.parse(**kwargs)
    except Exception as exc:
        emit('model.request.failed', workflow=workflow_name, claim_id=claim_id, model=model,
             duration_ms=round((monotonic() - started) * 1000), error_type=type(exc).__name__)
        raise
    usage = getattr(response, 'usage', None)
    fields = {}
    for key in ('input_tokens', 'output_tokens', 'total_tokens'):
        value = getattr(usage, key, None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            fields[key] = value
    emit('model.request.completed', workflow=workflow_name, claim_id=claim_id, model=model,
         duration_ms=round((monotonic() - started) * 1000), **fields)
    return response
