FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home appuser

COPY --chown=appuser:appuser main.py first_decision.py four_agents.py activity_log.py scoped_mock_client.py auth.py coverage_dates.py police_review.py review_insights.py policy_link.py phrase_analysis.py ./
COPY --chown=appuser:appuser agent-guidelines/ /app/agent-guidelines/
COPY --chown=appuser:appuser policy-rules/ /app/policy-rules/
COPY --chown=appuser:appuser templates/ /app/templates/

USER appuser

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
