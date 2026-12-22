"""Celery application for the Creator agent.

The queue is ``creator`` (set in :mod:`shared.runtime`); the API container runs
``uvicorn`` and a separate worker runs::

    celery -A app.worker.celery worker -Q creator -l INFO
"""

from __future__ import annotations

from shared.runtime import create_celery_app

celery = create_celery_app("creator", queue="creator")
