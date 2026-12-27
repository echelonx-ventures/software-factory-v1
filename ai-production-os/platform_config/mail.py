"""Sending email through a configured provider."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any, Dict


class MailError(Exception):
    """The provider did not accept the message."""


def send(
    config: Dict[str, Any], secrets: Dict[str, str], *, sender_name: str, to: str, subject: str, body: str
) -> None:
    message = EmailMessage()
    message["From"] = formataddr((sender_name, config["from_address"]))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        context = ssl.create_default_context()
        if config["security"] == "ssl":
            server = smtplib.SMTP_SSL(config["host"], config["port"], timeout=15, context=context)
        else:
            server = smtplib.SMTP(config["host"], config["port"], timeout=15)
        try:
            if config["security"] == "starttls":
                server.starttls(context=context)
            if config.get("username"):
                server.login(config["username"], secrets.get("password", ""))
            server.send_message(message)
        finally:
            # Not quit(): a problem after the message was accepted must not look
            # like a failure, or it would be sent again through the next provider
            server.close()
    except (OSError, smtplib.SMTPException) as exc:
        raise MailError(str(exc)) from exc
