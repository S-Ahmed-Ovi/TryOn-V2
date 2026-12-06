"""Outgoing email (password reset, email verification). SMTP from .env; standard library only.

Without TRYON_SMTP_HOST no email is sent: in development the link is printed to the log, and in production a platform admin
can create a password-reset link for a merchant from the admin page instead.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger("tryon.mail")


class Mailer:
    def __init__(self, settings) -> None:
        self.settings = settings
        self.sent: list[dict] = []                  # kept for tests and for the admin page (last few only)

    @property
    def enabled(self) -> bool:
        return bool(self.settings.smtp_host)

    def send(self, to: str, subject: str, text: str) -> bool:
        s = self.settings
        self.sent = (self.sent + [{"to": to, "subject": subject}])[-20:]
        if not self.enabled:
            if not s.production:
                log.info("Email not sent (no SMTP configured). To %s: %s\n%s", to, subject, text)
            return False
        msg = EmailMessage()
        msg["From"] = s.smtp_from or s.smtp_user or f"no-reply@{s.public_url.split('//')[-1].split('/')[0]}"
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        try:
            if s.smtp_port == 465:
                with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=15) as smtp:
                    self._login_send(smtp, msg)
            else:
                with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                    if s.smtp_tls:
                        smtp.starttls(context=ssl.create_default_context())
                    self._login_send(smtp, msg)
        except (OSError, smtplib.SMTPException) as exc:
            log.error("Could not send email to %s (%s): %s", to, subject, exc)
            return False
        return True

    def _login_send(self, smtp, msg) -> None:
        if self.settings.smtp_user:
            smtp.login(self.settings.smtp_user, self.settings.smtp_password)
        smtp.send_message(msg)
