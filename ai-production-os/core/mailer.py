"""
Email to customers, over SMTP.

Environment variables:
    MAIL_HOST, MAIL_PORT (default 587), MAIL_USERNAME, MAIL_PASSWORD
    MAIL_FROM   Sender address
    PUBLIC_URL  Address of the website, used for links in emails
"""

from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

import structlog

logger = structlog.get_logger("mailer")

MAIL_HOST = os.getenv("MAIL_HOST", "")
MAIL_PORT = int(os.getenv("MAIL_PORT") or "587")
MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
MAIL_FROM = os.getenv("MAIL_FROM", "")
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")


def is_configured() -> bool:
    return bool(MAIL_HOST and MAIL_FROM and PUBLIC_URL)


def send(to: str, subject: str, body: str) -> None:
    """Send a plain-text email. Failures are logged, not raised (runs in the background)."""
    message = EmailMessage()
    message["From"] = MAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    try:
        if MAIL_PORT == 465:
            server = smtplib.SMTP_SSL(MAIL_HOST, MAIL_PORT, timeout=15, context=context)
        else:
            server = smtplib.SMTP(MAIL_HOST, MAIL_PORT, timeout=15)
        with server:
            if MAIL_PORT != 465 and (server.ehlo() and server.has_extn("starttls")):
                server.starttls(context=context)
                server.ehlo()
            elif MAIL_PORT != 465 and MAIL_USERNAME:
                raise smtplib.SMTPException("Refusing to send the password without TLS")
            if MAIL_USERNAME:
                server.login(MAIL_USERNAME, MAIL_PASSWORD)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("email_failed", subject=subject, error=str(exc))
