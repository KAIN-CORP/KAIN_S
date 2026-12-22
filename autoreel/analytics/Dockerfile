FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY analytics/requirements.txt /app/analytics/requirements.txt
RUN pip install --no-cache-dir -r /app/analytics/requirements.txt

# Shared contracts are part of the build context (repository root).
COPY shared /app/shared
COPY analytics /app/analytics

WORKDIR /app/analytics

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
