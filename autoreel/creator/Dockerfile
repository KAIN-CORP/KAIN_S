FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

# FFmpeg is optional at runtime: the assembler falls back to the mock when it
# is missing. It is installed here so production containers can really render.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY creator/requirements.txt /app/creator/requirements.txt
RUN pip install --no-cache-dir -r /app/creator/requirements.txt

# Shared contracts are part of the build context (repo root).
COPY shared /app/shared
COPY creator /app/creator

WORKDIR /app/creator

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
