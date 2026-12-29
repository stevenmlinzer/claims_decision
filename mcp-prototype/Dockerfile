FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY --chown=1000:1000 . /app
USER 1000:1000

FROM base AS claims
CMD ["python", "mock_service.py"]
FROM base AS documents
CMD ["python", "mock_service.py"]
FROM base AS policies
CMD ["python", "mock_service.py"]
FROM base AS boundary
CMD ["python", "boundary_server.py"]
