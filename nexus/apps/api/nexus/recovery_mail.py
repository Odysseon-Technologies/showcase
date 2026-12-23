"""Deliver booking verification codes through the configured SMTP relay."""
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from fastapi import HTTPException

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MailRelay:
    host: str
    port: int
    sender: str
    mode: str
    username: str | None
    password: str | None

    @classmethod
    def configured(cls, *, demo: bool):
        host = os.getenv("RECOVERY_SMTP_HOST", "").strip()
        sender = os.getenv("RECOVERY_SMTP_FROM", "").strip()
        mode = os.getenv("RECOVERY_SMTP_MODE", "starttls")
        username = os.getenv("RECOVERY_SMTP_USERNAME")
        password = os.getenv("RECOVERY_SMTP_PASSWORD")
        try:
            port = int(os.getenv("RECOVERY_SMTP_PORT") or ("465" if mode == "tls" else "587"))
        except ValueError:
            port = 0
        local_capture = demo and host in {"127.0.0.1", "::1", "localhost"} and not username and not password
        if (
            not host or not sender or not 1 <= port <= 65535
            or mode not in {"starttls", "tls", "local"}
            or (mode == "local" and not local_capture)
            or bool(username) != bool(password)
        ):
            raise HTTPException(503, "Email verification is temporarily unavailable.")
        return cls(host, port, sender, mode, username, password)

    def deliver(self, recipient: str, subject: str, body: str, *, html: str | None = None):
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.sender
        message["To"] = recipient
        message.set_content(body)
        if html:
            message.add_alternative(html, subtype="html")
        context = ssl.create_default_context()
        connection = (
            smtplib.SMTP_SSL(self.host, self.port, timeout=5, context=context)
            if self.mode == "tls" else smtplib.SMTP(self.host, self.port, timeout=5)
        )
        with connection as relay:
            if self.mode == "starttls":
                relay.starttls(context=context)
            if self.username:
                relay.login(self.username, self.password)
            relay.send_message(message)

    def send(self, recipient: str, workspace: str, token: str):
        try:
            self.deliver(recipient, "Your NEXUS booking verification code",
                f"Use this code to access your bookings at {workspace}:\n\n"
                f"{token}\n\n"
                "The code expires in 10 minutes and can be used once. "
                "If you did not request it, you can ignore this email."
            )
        except (OSError, ValueError) as error:
            logger.warning("booking_recovery_delivery_failed error_type=%s", type(error).__name__)
