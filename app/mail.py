"""Outgoing email. SMTP (Brevo) when configured; console output in dev and test.

Routes send mail as a background task, after the response, so a slow SMTP server
never delays the page, and "forgot password" responds identically whether or not
the email has an account.
"""

import logging
import smtplib
import sys
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from typing import Protocol

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
SMTP_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    body: str


class Mailer(Protocol):
    def send(self, email: OutgoingEmail) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send(self, email: OutgoingEmail) -> None:
        settings = self._settings
        if not (settings.smtp_host and settings.smtp_user and settings.smtp_password):
            raise RuntimeError("SMTP is not configured")
        message = EmailMessage()
        sender = settings.email_from or settings.smtp_user
        message["From"] = formataddr((settings.email_from_name, sender))
        message["To"] = email.to
        message["Subject"] = email.subject
        message.set_content(email.body)
        try:
            with smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS
            ) as smtp:
                smtp.starttls()
                smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as error:
            # Type only: SMTP errors can echo addresses. Never log the recipient.
            logger.error(
                "email send failed subject=%r error=%s", email.subject, type(error).__name__
            )
            return
        logger.info("email sent subject=%r", email.subject)


class ConsoleMailer:
    """Development stand-in: prints the email so links can be clicked locally."""

    def send(self, email: OutgoingEmail) -> None:
        print(  # deliberate dev output, not a log line
            f"\n----- DEV EMAIL (not sent) -----\nTo: {email.to}\nSubject: {email.subject}\n\n"
            f"{email.body}\n--------------------------------\n",
            file=sys.stderr,
            flush=True,
        )


def get_mailer() -> Mailer:
    settings = get_settings()
    if settings.smtp_configured:
        return SmtpMailer(settings)
    return ConsoleMailer()  # prod cannot get here: settings refuse prod without SMTP
