"""Celery application for the Tester worker (listen on the ``tester`` queue).

Run::

    celery -A app.worker.celery worker --loglevel=info -Q tester
"""

from __future__ import annotations

from shared.runtime import create_celery_app

celery = create_celery_app("tester", queue="tester")
