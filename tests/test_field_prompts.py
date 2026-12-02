"""A rejected field is asked again before the rest of the form is collected."""

from __future__ import annotations

from datetime import datetime

import pytest

from scheduler.cli.auth_menu import AuthMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response
from scheduler.domain.field_rules import (
    normalizeIlstuEmail,
    requireCadence,
    requirePassword,
    requirePositiveCount,
    requireWindowEnd,
)


class ScriptedIO:
    def __init__(self, answers):
        self._answers = iter(answers)

    def _next(self, _prompt=""):
        return next(self._answers)


def script_input(monkeypatch, answers):
    scripted = ScriptedIO(answers)
    monkeypatch.setattr("builtins.input", scripted._next)
    monkeypatch.setattr("getpass.getpass", scripted._next)


def test_promptRepeatsOnlyTheRejectedValue(monkeypatch, capsys):
    script_input(monkeypatch, ["0", "nope", "30"])
    value = ConsoleIO().prompt_optional_int("Duration (minutes)", validate=requirePositiveCount)
    assert value == 30
    output = capsys.readouterr().out
    assert "must be positive" in output
    assert "valid integer" in output


def test_promptRepeatsAWindowEndThatIsTooEarly(monkeypatch, capsys):
    script_input(monkeypatch, ["2026-01-01 10:00", "2026-01-02 10:00"])
    start = datetime(2026, 1, 1, 12, 0)
    end = ConsoleIO().prompt_optional_date_time(
        "Window End",
        validate=lambda value: requireWindowEnd(start, value),
    )
    assert end == datetime(2026, 1, 2, 10, 0)
    assert "windowEnd must be after windowStart" in capsys.readouterr().out


def test_promptAcceptsCadenceWithoutAskingAgain(monkeypatch, capsys):
    script_input(monkeypatch, ["monthly", "Weekly"])
    assert ConsoleIO().prompt_until_valid("Cadence", requireCadence) == "weekly"
    assert "cadence must be once, daily, or weekly" in capsys.readouterr().out


def test_promptOptionalEmailCancelsOnBlankInput(monkeypatch, capsys):
    script_input(monkeypatch, [""])
    assert ConsoleIO().prompt_optional_email("Email", normalizeIlstuEmail) is None


def test_promptOptionalEmailRetriesInvalidFormatThenCancels(monkeypatch, capsys):
    script_input(monkeypatch, ["not-an-email", ""])
    assert ConsoleIO().prompt_optional_email("Email", normalizeIlstuEmail) is None
    assert "valid email address" in capsys.readouterr().out


def test_promptOptionalEmailAcceptsValidInput(monkeypatch):
    script_input(monkeypatch, ["Ada@ILSTU.edu"])
    assert ConsoleIO().prompt_optional_email("Email", normalizeIlstuEmail) == "ada@ilstu.edu"


def test_loginCancelsWhenEmailLeftBlank(monkeypatch, capsys):
    script_input(monkeypatch, [""])
    AuthMenu(ConsoleIO(), SessionState(), None, None, None, None)._handle_login_flow()
    assert "Login cancelled." in capsys.readouterr().out


def test_registerCancelsWhenEmailLeftBlank(monkeypatch, capsys):
    script_input(monkeypatch, [""])

    class Users:
        def checkRegistrationEmail(self, email):
            raise AssertionError("validate should not run on blank input")

    AuthMenu(ConsoleIO(), SessionState(), None, Users(), None, None)._handle_register_flow()
    assert "Account creation cancelled." in capsys.readouterr().out


def test_registerRetriesEachFieldBeforeSubmitting(monkeypatch, capsys):
    script_input(
        monkeypatch,
        [
            "taken@ilstu.edu",
            "Ada@ILSTU.edu",
            "short",
            "secret12",
            "",
            "Ada",
            "Lovelace",
        ],
    )

    class Users:
        def checkRegistrationEmail(self, email):
            normalized = normalizeIlstuEmail(email)
            if normalized == "taken@ilstu.edu":
                raise ValueError("An account with this email already exists")
            return normalized

        def handleRegisterUser(self, request):
            self.request = request
            return Response(Response.OK)

    users = Users()
    AuthMenu(ConsoleIO(), SessionState(), None, users, None, None)._handle_register_flow()

    assert users.request == {
        "email": "ada@ilstu.edu",
        "password": "secret12",
        "firstName": "Ada",
        "lastName": "Lovelace",
    }
    output = capsys.readouterr().out
    assert "already exists" in output
    assert "at least 8 characters" in output
    assert "First name is required" in output
    assert "Account created." in output


def test_profileRejectsTheEmailBeforeTheOtherFields(monkeypatch, capsys):
    script_input(monkeypatch, ["ada@gmail.com", "", "", "", "notes", ""])

    class Users:
        def handleGetProfile(self, request):
            return Response(
                Response.OK,
                data={
                    "email": "ada@ilstu.edu",
                    "firstName": "Ada",
                    "lastName": "Lovelace",
                    "description": "",
                },
            )

        def checkProfileEmail(self, token, email):
            return normalizeIlstuEmail(email)

        def handleUpdateProfile(self, request):
            self.request = request
            return Response(Response.OK)

        def handleChangePassword(self, request):
            raise AssertionError("password change should not start")

    users = Users()
    ProfileMenu(ConsoleIO(), SessionState(), users, None)._handle_view_and_update_profile("token")

    assert users.request["email"] == "ada@ilstu.edu"
    assert users.request["firstName"] == "Ada"
    assert users.request["description"] == "notes"
    assert "Email must end with @ilstu.edu" in capsys.readouterr().out


def test_profileRetriesAWrongCurrentPassword(monkeypatch):
    script_input(
        monkeypatch,
        ["", "", "", "", "wrong123", "secret12", "secret12", "secret12"],
    )

    class Users:
        def __init__(self):
            self.passwords = []

        def handleGetProfile(self, request):
            return Response(
                Response.OK,
                data={
                    "email": "ada@ilstu.edu",
                    "firstName": "Ada",
                    "lastName": "Lovelace",
                    "description": "Keeps this bio",
                },
            )

        def checkProfileEmail(self, token, email):
            return normalizeIlstuEmail(email)

        def handleUpdateProfile(self, request):
            self.request = request
            return Response(Response.OK)

        def verifyPassword(self, request):
            self.passwords.append(request["currentPassword"])
            if request["currentPassword"] != "secret12":
                return Response(Response.FORBIDDEN, message="Password is incorrect")
            return Response(Response.OK)

        def handleChangePassword(self, request):
            if request["currentPassword"] != "secret12":
                return Response(Response.FORBIDDEN, message="Password is incorrect")
            return Response(Response.OK)

    users = Users()
    ProfileMenu(ConsoleIO(), SessionState(), users, None)._handle_view_and_update_profile("token")
    assert users.passwords == ["wrong123", "secret12"]
    assert users.request["description"] == "Keeps this bio"


@pytest.mark.parametrize(
    "password",
    ["short", "lettersonly", "12345678"],
)
def test_passwordRuleMessageStaysTheSame(password):
    with pytest.raises(ValueError, match="at least 8 characters"):
        requirePassword(password)
    assert requirePassword("secret12") == "secret12"
