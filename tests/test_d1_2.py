"""D1-2: EmailService and the mailFailed status."""

from __future__ import annotations

import base64
import json
import smtplib
import urllib.error
import urllib.request
from io import BytesIO

import pytest

from scheduler.application import buildApplication
from scheduler.controllers.response import respond
from scheduler.infrastructure.duckdb_connection import DuckDBConnection
from scheduler.infrastructure.email_service import EmailService, MailDeliveryError

SMTP_VARIABLES = ("HOST", "PORT", "FROM", "USERNAME", "PASSWORD")


@pytest.fixture(autouse=True)
def clearSmtpEnvironment(monkeypatch):
    for name in SMTP_VARIABLES:
        monkeypatch.delenv(f"SCHEDULER_SMTP_{name}", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SCHEDULER_RESEND_API_KEY", raising=False)


def test_consoleModePrints(capsys):
    EmailService(host="console", sender="noreply@ilstu.edu").sendEmail("a@ilstu.edu", "Hi", "Body")
    output = capsys.readouterr().out
    assert "a@ilstu.edu" in output and "Hi" in output and "Body" in output


def test_consoleModeNeedsNoSender(capsys):
    EmailService(host="console").sendEmail("a@ilstu.edu", "Hi", "Body")
    assert "Body" in capsys.readouterr().out


def test_emptyHostRaises():
    with pytest.raises(MailDeliveryError):
        EmailService(host="", sender="x").sendEmail("a@ilstu.edu", "Hi", "Body")


def test_realHostWithoutSenderRaises():
    with pytest.raises(MailDeliveryError, match="SCHEDULER_SMTP_FROM"):
        EmailService(host="smtp.example.com").sendEmail("a@ilstu.edu", "Hi", "Body")


def test_constructorNeverRaises(monkeypatch):
    monkeypatch.setenv("SCHEDULER_SMTP_PORT", "not-a-number")
    EmailService()


def test_settingsComeFromEnvironment(monkeypatch, capsys):
    monkeypatch.setenv("SCHEDULER_SMTP_HOST", "console")
    EmailService().sendEmail("a@ilstu.edu", "Hi", "Body")
    assert "Body" in capsys.readouterr().out


def test_smtpErrorBecomesMailDeliveryError(monkeypatch):
    def refuse(*args, **kwargs):
        raise smtplib.SMTPConnectError(421, "unavailable")
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    with pytest.raises(MailDeliveryError):
        EmailService(host="smtp.example.com", sender="x@ilstu.edu").sendEmail("a@ilstu.edu", "Hi", "Body")


def test_smtpLoginWhenUsernameSet(monkeypatch):
    calls = []

    class FakeSmtp:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            calls.append(("starttls",))

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, message):
            calls.append(("send", message["To"], message["From"]))

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    EmailService(host="smtp.example.com", sender="x@ilstu.edu", username="u", password="p").sendEmail(
        "a@ilstu.edu", "Hi", "Body"
    )
    assert calls == [
        ("connect", "smtp.example.com", 587),
        ("starttls",),
        ("login", "u", "p"),
        ("send", "a@ilstu.edu", "x@ilstu.edu"),
    ]


def test_bulkEmailNamesFailedAddress(monkeypatch):
    service = EmailService(host="console")
    sent = []

    def fakeSend(to, subject, body):
        if to == "bad@ilstu.edu":
            raise MailDeliveryError("down")
        sent.append(to)

    monkeypatch.setattr(service, "sendEmail", fakeSend)
    with pytest.raises(MailDeliveryError, match="bad@ilstu.edu"):
        service.sendBulkEmail(["a@ilstu.edu", "bad@ilstu.edu", "c@ilstu.edu"], "Hi", "Body")
    assert sent == ["a@ilstu.edu"]


def test_bulkEmailSendsToEach(capsys):
    EmailService(host="console").sendBulkEmail(["a@ilstu.edu", "b@ilstu.edu"], "Hi", "Body")
    output = capsys.readouterr().out
    assert "a@ilstu.edu" in output and "b@ilstu.edu" in output


def test_attachmentPrintsNameAndSize(capsys):
    EmailService(host="console").sendEmailWithAttachment("a@ilstu.edu", "Hi", "Body", "meeting.ics", b"12345")
    output = capsys.readouterr().out
    assert "meeting.ics" in output and "5 bytes" in output and "12345" not in output


def test_buildApplicationWithoutMailSettings():
    app = buildApplication(DuckDBConnection(":memory:"), "test-secret")
    assert isinstance(app.emailService, EmailService)


def test_respondMapsMailDeliveryError():
    def fails():
        raise MailDeliveryError("x")
    result = respond(fails)
    assert result.status == "mailFailed" and result.message == "x"


def test_resendRequiresApiKey():
    with pytest.raises(MailDeliveryError, match="RESEND_API_KEY"):
        EmailService(host="resend", sender="noreply@ilstu.edu").sendEmail("a@ilstu.edu", "Hi", "Body")


def test_resendRequiresSender():
    with pytest.raises(MailDeliveryError, match="SCHEDULER_SMTP_FROM"):
        EmailService(host="resend", apiKey="re_test").sendEmail("a@ilstu.edu", "Hi", "Body")


def test_resendPostsPlainText(monkeypatch):
    captured = {}

    class FakeResponse:
        def read(self):
            return b'{"id":"abc"}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fakeUrlopen(request, timeout=30):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["authorization"] = request.get_header("Authorization")
        captured["userAgent"] = request.get_header("User-agent")
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fakeUrlopen)
    EmailService(host="resend", sender="Scheduler <noreply@ilstu.edu>", apiKey="re_test").sendEmail(
        "a@ilstu.edu", "Hi", "Body"
    )
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["method"] == "POST"
    assert captured["authorization"] == "Bearer re_test"
    assert captured["userAgent"] == "SchedulerMailer/1.0"
    assert captured["payload"] == {
        "from": "Scheduler <noreply@ilstu.edu>",
        "to": ["a@ilstu.edu"],
        "subject": "Hi",
        "text": "Body",
    }


def test_resendAttachmentIsBase64(monkeypatch):
    captured = {}

    class FakeResponse:
        def read(self):
            return b'{"id":"abc"}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fakeUrlopen(request, timeout=30):
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fakeUrlopen)
    EmailService(host="resend", sender="noreply@ilstu.edu", apiKey="re_test").sendEmailWithAttachment(
        "a@ilstu.edu", "Hi", "Body", "meeting.ics", b"BEGIN:VCALENDAR"
    )
    attachment = captured["payload"]["attachments"][0]
    assert attachment["filename"] == "meeting.ics"
    assert attachment["content"] == base64.b64encode(b"BEGIN:VCALENDAR").decode("ascii")


def test_resendHttpErrorBecomesMailDeliveryError(monkeypatch):
    def fakeUrlopen(request, timeout=30):
        raise urllib.error.HTTPError(
            url=request.full_url,
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=BytesIO(b'{"message":"invalid api key"}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", fakeUrlopen)
    with pytest.raises(MailDeliveryError, match="Resend HTTP 401"):
        EmailService(host="resend", sender="noreply@ilstu.edu", apiKey="bad").sendEmail(
            "a@ilstu.edu", "Hi", "Body"
        )


def test_resendApiKeyFromEnvironment(monkeypatch):
    captured = {}

    class FakeResponse:
        def read(self):
            return b'{"id":"abc"}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fakeUrlopen(request, timeout=30):
        captured["authorization"] = request.get_header("Authorization")
        return FakeResponse()

    monkeypatch.setenv("RESEND_API_KEY", "re_from_env")
    monkeypatch.setenv("SCHEDULER_SMTP_HOST", "resend")
    monkeypatch.setenv("SCHEDULER_SMTP_FROM", "noreply@ilstu.edu")
    monkeypatch.setattr(urllib.request, "urlopen", fakeUrlopen)
    EmailService().sendEmail("a@ilstu.edu", "Hi", "Body")
    assert captured["authorization"] == "Bearer re_from_env"


def test_buildApplicationWithResendHost():
    app = buildApplication(DuckDBConnection(":memory:"), "test-secret", mailHost="resend")
    assert app.emailService._host == "resend"
    app.close()
