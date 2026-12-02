"""Sends every email the app produces, or prints it in console mode.

Services pass in the recipient, subject, and body; the text itself comes
from the template factories. Settings left as None are read from the
SCHEDULER_SMTP_* and RESEND_API_KEY environment variables.

Delivery modes:

- host ``console``: print the email. No sender or API key needed.
- host ``resend``: send through Resend's HTTP API. Needs ``RESEND_API_KEY``
  (or ``SCHEDULER_RESEND_API_KEY``) and a sender address.
- any other host: send through SMTP as before.

Any failure to send becomes MailDeliveryError.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Iterable, Optional


class MailDeliveryError(Exception):
    """Raised when an email cannot be sent."""


class EmailService:
    """SMTP / Resend sender with a console mode for tests and local development.

    The constructor never raises. Missing settings are reported when an
    email is sent. With a username, the SMTP connection uses STARTTLS and logs in.
    """
    CONSOLE = "console"
    RESEND = "resend"
    DEFAULT_PORT = 587
    RESEND_API_URL = "https://api.resend.com/emails"
    # Cloudflare rejects Python's default urllib user agent (error 1010).
    RESEND_USER_AGENT = "SchedulerMailer/1.0"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        sender: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        apiKey: Optional[str] = None,
    ):
        self._host = host if host is not None else os.environ.get("SCHEDULER_SMTP_HOST")
        self._port = port if port is not None else self._portFromEnvironment()
        self._senderAddress = sender if sender is not None else os.environ.get("SCHEDULER_SMTP_FROM")
        self._username = username if username is not None else os.environ.get("SCHEDULER_SMTP_USERNAME")
        self._password = password if password is not None else os.environ.get("SCHEDULER_SMTP_PASSWORD")
        self._apiKey = apiKey if apiKey is not None else self._apiKeyFromEnvironment()

    def sendEmail(
        self,
        to: str,
        subject: str,
        body: str,
        replyTo: Optional[str] = None,
        html: Optional[str] = None,
        senderName: Optional[str] = None,
    ) -> None:
        """Send one email, or print it in console mode.

        replyTo, html, and senderName are optional. The address in From stays
        the configured sender; senderName only changes the display name.
        """
        if self._host == self.RESEND:
            self._deliverViaResend(to, subject, body, replyTo=replyTo, html=html, senderName=senderName)
            return
        self._deliver(self._buildMessage(to, subject, body, replyTo=replyTo, html=html, senderName=senderName))

    def sendBulkEmail(self, toList: Iterable[str], subject: str, body: str) -> None:
        """Send the same email to each address. Emails sent before a failure stay sent."""
        for to in toList:
            try:
                self.sendEmail(to, subject, body)
            except MailDeliveryError as error:
                raise MailDeliveryError(f"Email to {to} was not sent: {error}") from error

    def sendEmailWithAttachment(self, to: str, subject: str, body: str, filename: str, content: bytes) -> None:
        """Send one email with content attached as filename. Console mode prints the size, not the bytes."""
        if self._host == self.RESEND:
            self._deliverViaResend(to, subject, body, filename=filename, content=content)
            return
        message = self._buildMessage(to, subject, body)
        mimeType, _ = mimetypes.guess_type(filename)
        maintype, subtype = (mimeType or "application/octet-stream").split("/", 1)
        message.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)
        self._deliver(message, attachment=f"{filename} ({len(content)} bytes)")

    def _buildMessage(
        self,
        to: str,
        subject: str,
        body: str,
        replyTo: Optional[str] = None,
        html: Optional[str] = None,
        senderName: Optional[str] = None,
    ) -> EmailMessage:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        fromHeader = self._fromHeader(senderName)
        if fromHeader:
            message["From"] = fromHeader
        if replyTo:
            message["Reply-To"] = replyTo
        message.set_content(body)
        if html:
            message.add_alternative(html, subtype="html")
        return message

    def _deliver(self, message: EmailMessage, attachment: Optional[str] = None) -> None:
        if not self._host:
            raise MailDeliveryError("SMTP host is not set (SCHEDULER_SMTP_HOST)")
        if self._host == self.CONSOLE:
            self._print(message, attachment)
            return
        if not self._senderAddress:
            raise MailDeliveryError("Sender address is not set (SCHEDULER_SMTP_FROM)")
        try:
            with smtplib.SMTP(self._host, self._port, timeout=30) as smtp:
                if self._username:
                    smtp.starttls()
                    smtp.login(self._username, self._password or "")
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError) as error:
            raise MailDeliveryError(f"Email to {message['To']} was not sent: {error}") from error

    def _deliverViaResend(
        self,
        to: str,
        subject: str,
        body: str,
        filename: Optional[str] = None,
        content: Optional[bytes] = None,
        replyTo: Optional[str] = None,
        html: Optional[str] = None,
        senderName: Optional[str] = None,
    ) -> None:
        if not self._apiKey:
            raise MailDeliveryError("Resend API key is not set (RESEND_API_KEY)")
        if not self._senderAddress:
            raise MailDeliveryError("Sender address is not set (SCHEDULER_SMTP_FROM)")

        payload: dict = {
            "from": self._fromHeader(senderName) or self._senderAddress,
            "to": [to],
            "subject": subject,
            "text": body,
        }
        if replyTo:
            payload["reply_to"] = replyTo
        if html:
            payload["html"] = html
        if filename is not None and content is not None:
            payload["attachments"] = [
                {
                    "filename": filename,
                    "content": base64.b64encode(content).decode("ascii"),
                }
            ]

        request = urllib.request.Request(
            self.RESEND_API_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._apiKey}",
                "Content-Type": "application/json",
                "User-Agent": self.RESEND_USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise MailDeliveryError(
                f"Email to {to} was not sent: Resend HTTP {error.code}: {detail}"
            ) from error
        except urllib.error.URLError as error:
            raise MailDeliveryError(f"Email to {to} was not sent: {error}") from error

    def _fromHeader(self, senderName: Optional[str]) -> Optional[str]:
        """Keep the authenticated address and, when asked, replace only the display name."""
        if not senderName:
            return self._senderAddress
        address = self._bareAddress()
        cleaned = senderName.replace('"', "").replace("\r", "").replace("\n", "")
        if not address:
            return cleaned
        return f'"{cleaned}" <{address}>'

    def _bareAddress(self) -> Optional[str]:
        raw = (self._senderAddress or "").strip()
        if not raw:
            return None
        if "<" in raw and raw.endswith(">"):
            return raw[raw.rfind("<") + 1:-1].strip()
        return raw

    @staticmethod
    def _print(message: EmailMessage, attachment: Optional[str]) -> None:
        print(f"To: {message['To']}")
        print(f"Subject: {message['Subject']}")
        if message["Reply-To"]:
            print(f"Reply-To: {message['Reply-To']}")
        if attachment:
            print(f"Attachment: {attachment}")
        print()
        print(message.get_body(preferencelist=("plain",)).get_content())

    @classmethod
    def _portFromEnvironment(cls) -> int:
        try:
            return int(os.environ.get("SCHEDULER_SMTP_PORT") or cls.DEFAULT_PORT)
        except ValueError:
            return cls.DEFAULT_PORT

    @staticmethod
    def _apiKeyFromEnvironment() -> Optional[str]:
        return os.environ.get("RESEND_API_KEY") or os.environ.get("SCHEDULER_RESEND_API_KEY")
