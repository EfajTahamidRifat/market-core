"""Queue and deliver notifications.

`queue_email` only inserts a row in the caller's transaction. The Celery task is
dispatched after the transaction commits, so a rolled-back action never sends mail.
"""

from __future__ import annotations

import logging

from sqlalchemy import event, select

from app.common.time import utcnow
from app.extensions import db
from app.modules.notifications.mailer import send_email
from app.modules.notifications.models import Notification
from app.modules.notifications.templates import TEMPLATES, render

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
_PENDING_KEY = "pending_notification_ids"


def queue_email(recipient: str, template: str, context: dict, user_id: int | None = None):
    if template not in TEMPLATES:
        raise ValueError(f"Unknown template {template!r}")
    notification = Notification(
        user_id=user_id, recipient=recipient, template=template, context=context
    )
    db.session.add(notification)
    db.session.flush()
    db.session.info.setdefault(_PENDING_KEY, []).append(notification.id)
    return notification


def _dispatch_after_commit(session) -> None:
    ids = session.info.pop(_PENDING_KEY, [])
    if not ids:
        return
    from app.tasks import send_notification_task

    for notification_id in ids:
        try:
            send_notification_task.delay(notification_id)
        except Exception:
            # Broker down: the row stays pending and the retry job picks it up later.
            logger.exception("notification_enqueue_failed", extra={"id": notification_id})


def _discard_on_rollback(session) -> None:
    session.info.pop(_PENDING_KEY, None)


def _after_soft_rollback(session, previous_transaction) -> None:
    _discard_on_rollback(session)


def register_session_hooks() -> None:
    if not event.contains(db.session, "after_commit", _dispatch_after_commit):
        event.listen(db.session, "after_commit", _dispatch_after_commit)
        event.listen(db.session, "after_soft_rollback", _after_soft_rollback)


def deliver(notification_id: int) -> str:
    """Send one notification. Returns its final status. Errors are recorded, not hidden."""
    notification = db.session.execute(
        select(Notification).where(Notification.id == notification_id).with_for_update()
    ).scalar_one_or_none()
    if notification is None:
        return "missing"
    if notification.status != "pending":
        db.session.commit()
        return notification.status
    notification.attempts += 1
    try:
        subject, body = render(notification.template, notification.context)
        send_email(notification.recipient, subject, body)
    except Exception as exc:
        notification.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        if notification.attempts >= MAX_ATTEMPTS:
            notification.status = "failed"
        logger.warning(
            "notification_send_failed",
            extra={"id": notification.id, "attempts": notification.attempts},
        )
        db.session.commit()
        if notification.status == "pending":
            raise
        return notification.status
    notification.status = "sent"
    notification.sent_at = utcnow()
    db.session.commit()
    return "sent"


def pending_ids(limit: int = 200) -> list[int]:
    rows = db.session.execute(
        select(Notification.id)
        .where(Notification.status == "pending", Notification.attempts < MAX_ATTEMPTS)
        .order_by(Notification.id)
        .limit(limit)
    ).scalars()
    return list(rows)
