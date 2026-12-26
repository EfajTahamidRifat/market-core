"""Email delivery backends."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app

logger = logging.getLogger(__name__)

# Messages sent with the "memory" backend, used by tests.
OUTBOX: list[EmailMessage] = []


def send_email(recipient: str, subject: str, body: str) -> None:
    cfg = current_app.config
    message = EmailMessage()
    message["From"] = cfg["MAIL_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    backend = cfg["MAIL_BACKEND"]
    if backend == "memory":
        OUTBOX.append(message)
    elif backend == "console":
        logger.info("email_console", extra={"to": recipient, "subject": subject})
    elif backend == "smtp":
        with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=15) as smtp:
            if cfg["SMTP_USE_TLS"]:
                smtp.starttls(context=ssl.create_default_context())
            if cfg["SMTP_USERNAME"]:
                smtp.login(cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
            smtp.send_message(message)
    else:
        raise RuntimeError(f"Unknown MAIL_BACKEND {backend!r}")
