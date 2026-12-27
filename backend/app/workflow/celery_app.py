"""Compatibility import for the pre-platform Celery path.

New code must import from :mod:`app.platform.jobs.celery_app`.  This module
remains for one release cycle so existing worker commands and integrations do
not break during the platform extraction.
"""

from app.platform.jobs.celery_app import celery_app, create_celery_app

__all__ = ["celery_app", "create_celery_app"]
