"""Celery application and background tasks.

Run a worker with `celery -A app.tasks worker` and the scheduler with
`celery -A app.tasks beat`. Each task runs inside a Flask app context.
"""

from __future__ import annotations

import logging
import os

from celery import Celery, Task
from celery.schedules import crontab

logger = logging.getLogger(__name__)

celery = Celery("market_core")
celery.conf.update(
    broker_url=os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/2"),
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    timezone="UTC",
    beat_schedule={
        "expire-reservations": {"task": "market.expire_reservations", "schedule": 60.0},
        "reconcile-payments": {"task": "market.reconcile_payments", "schedule": 300.0},
        "retry-notifications": {"task": "market.retry_notifications", "schedule": 120.0},
        "purge-expired-tokens": {
            "task": "market.purge_expired_tokens",
            "schedule": crontab(minute=17, hour=3),
        },
    },
)

_flask_app = None


def get_flask_app():
    global _flask_app
    if _flask_app is None:
        from app import create_app

        _flask_app = create_app()
    return _flask_app


def bind_flask_app(app) -> None:
    """Used by the app factory and tests so tasks reuse an existing app."""
    global _flask_app
    _flask_app = app


class AppContextTask(Task):
    abstract = True

    def __call__(self, *args, **kwargs):
        from flask import has_app_context

        if has_app_context():
            return self.run(*args, **kwargs)
        with get_flask_app().app_context():
            return self.run(*args, **kwargs)


celery.Task = AppContextTask


@celery.task(
    name="market.send_notification",
    bind=True,
    max_retries=4,
    default_retry_delay=30,
)
def send_notification_task(self, notification_id: int) -> str:
    from app.extensions import db
    from app.modules.notifications.service import deliver

    try:
        return deliver(notification_id)
    except Exception as exc:
        db.session.rollback()
        raise self.retry(exc=exc, countdown=30 * (2**self.request.retries)) from exc


@celery.task(name="market.retry_notifications")
def retry_notifications_task() -> int:
    from app.modules.notifications.service import pending_ids

    ids = pending_ids()
    for notification_id in ids:
        send_notification_task.delay(notification_id)
    return len(ids)


@celery.task(name="market.expire_reservations")
def expire_reservations_task() -> int:
    from app.modules.checkout.service import expire_stale_orders

    return expire_stale_orders()


@celery.task(name="market.reconcile_payments")
def reconcile_payments_task() -> int:
    from app.modules.payments.service import reconcile_pending_payments

    return reconcile_pending_payments()


@celery.task(name="market.purge_expired_tokens")
def purge_expired_tokens_task() -> int:
    from app.modules.identity.service import purge_expired_tokens

    return purge_expired_tokens()
