FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY publisher/requirements.txt /app/publisher/requirements.txt
RUN pip install --no-cache-dir -r /app/publisher/requirements.txt

# Chromium for the real browser driver. Tests never need it (MockBrowserDriver).
RUN playwright install --with-deps chromium

COPY shared /app/shared
COPY publisher /app/publisher

WORKDIR /app/publisher

EXPOSE 8010

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
