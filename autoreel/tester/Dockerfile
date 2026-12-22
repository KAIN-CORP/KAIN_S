FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY tester/requirements.txt /app/tester/requirements.txt
RUN pip install --no-cache-dir -r /app/tester/requirements.txt

# Shared contracts are part of the build context (repo root).
COPY shared /app/shared
COPY tester /app/tester

WORKDIR /app/tester

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
