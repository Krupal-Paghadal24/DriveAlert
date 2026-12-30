from __future__ import annotations

import logging
from typing import Protocol

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

BREVO_SMTP_URL = "https://api.brevo.com/v3/smtp/email"


class EmailSendError(RuntimeError):
    """Raised when sending an email through Brevo fails or times out."""


class EmailSender(Protocol):
    def send_login_code(self, to_email: str, code: str, ttl_minutes: int) -> None:
        ...

    def send_drive_reminder(
        self,
        to_email: str,
        *,
        company: str,
        role_title: str,
        deadline_ist: str,
        eligibility_status: str,
        reasons: list[str],
    ) -> None:
        ...


class BrevoEmailSender:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = settings.brevo_api_key
        self._sender_email = settings.brevo_sender_email
        self._timeout = settings.brevo_timeout_seconds
        self._transport = transport

    def _send_email(self, *, to_email: str, subject: str, text_content: str) -> None:
        if not self._api_key or not self._sender_email:
            logger.warning("Brevo email settings are not configured")
            raise EmailSendError("Email service is not configured")

        payload = {
            "sender": {"name": "DriveAlert", "email": self._sender_email},
            "to": [{"email": to_email}],
            "subject": subject,
            "textContent": text_content,
        }
        headers = {
            "api-key": self._api_key,
            "accept": "application/json",
            "content-type": "application/json",
        }

        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(BREVO_SMTP_URL, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            logger.warning("Brevo request timed out")
            raise EmailSendError("Email service timed out") from exc
        except httpx.RequestError as exc:
            logger.warning("Brevo request failed (%s)", type(exc).__name__)
            raise EmailSendError("Email service unreachable") from exc

        if response.status_code < 200 or response.status_code >= 300:
            logger.warning("Brevo returned HTTP %s", response.status_code)
            raise EmailSendError("Email service rejected request")

    def send_login_code(self, to_email: str, code: str, ttl_minutes: int) -> None:
        self._send_email(
            to_email=to_email,
            subject="Your DriveAlert login code",
            text_content=(
                f"Your DriveAlert login code is: {code}\n\n"
                f"It expires in {ttl_minutes} minutes and can be used once.\n"
                "If you did not request this code, you can ignore this email."
            ),
        )

    def send_drive_reminder(
        self,
        to_email: str,
        *,
        company: str,
        role_title: str,
        deadline_ist: str,
        eligibility_status: str,
        reasons: list[str],
    ) -> None:
        if eligibility_status == "eligible":
            elig_line = "Eligibility: Eligible based on your current profile."
        else:
            missing = "; ".join(reasons) if reasons else "Complete your profile to confirm."
            elig_line = f"Eligibility: Incomplete profile ({missing})."

        self._send_email(
            to_email=to_email,
            subject=f"DriveAlert reminder: {company} ({role_title}) closes soon",
            text_content=(
                f"Reminder: {company} — {role_title} closes at {deadline_ist}.\n\n"
                f"{elig_line}\n\n"
                "If you have already applied, please mark it as applied in DriveAlert.\n"
                "Verify with the official notice."
            ),
        )
