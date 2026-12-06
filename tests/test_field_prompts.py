"""A rejected field is asked again before the rest of the form is collected."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from scheduler.cli.auth_menu import AuthMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response
from scheduler.domain.field_rules import (
    normalizeIlstuEmail,
    requireCadence,
    requireDate,
    requireLastHeldOnOrAfterFirstHeld,
    requirePassword,
    requirePositiveCount,
    requireTime,
    requireWeekdays,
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


def test_loginMenuDispatchesToAuthController(monkeypatch):
    script_input(monkeypatch, ["Ada@ILSTU.edu", "secret12"])

    class Auth:
        def handleLogin(self, request):
            self.request = request
            return Response(
                Response.OK,
                data={"token": "signed-session-token"},
            )

    auth = Auth()
    state = SessionState()
    AuthMenu(ConsoleIO(), state, auth, None, None, None)._handle_login_flow()

    assert auth.request == {"email": "ada@ilstu.edu", "password": "secret12"}
    assert state.get_token() == "signed-session-token"


def test_recoveryMenuDispatchesRequestToController(monkeypatch):
    script_input(monkeypatch, ["1", "ada@ilstu.edu"])

    class Recovery:
        def handleForgotPassword(self, request):
            self.request = request
            return Response(Response.OK)

    recovery = Recovery()
    AuthMenu(ConsoleIO(), SessionState(), None, None, recovery, None)._handle_recovery_flow()

    assert recovery.request == {"email": "ada@ilstu.edu"}


def test_recoveryMenuDispatchesResetToController(monkeypatch):
    script_input(monkeypatch, ["2", "reset-token", "newpass12"])

    class Recovery:
        def checkResetToken(self, token):
            self.checked_token = token

        def handleResetPassword(self, request):
            self.request = request
            return Response(Response.OK)

    recovery = Recovery()
    AuthMenu(ConsoleIO(), SessionState(), None, None, recovery, None)._handle_recovery_flow()

    assert recovery.checked_token == "reset-token"
    assert recovery.request == {"token": "reset-token", "newPassword": "newpass12"}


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


def test_requireDateParsesIsoFormatAndRejectsOtherFormats():
    assert requireDate("2027-01-12") == date(2027, 1, 12)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        requireDate("01/12/2027")


def test_requireTimeParses24HourFormatAndRejectsOtherFormats():
    assert requireTime("09:35") == time(9, 35)
    with pytest.raises(ValueError, match="HH:MM"):
        requireTime("9:35 AM")


@pytest.mark.parametrize(
    "raw,expected",
    [("Tu/Th", [1, 3]), ("m,W,F", [0, 2, 4]), ("su", [6])],
)
def test_requireWeekdaysParsesKnownCodes(raw, expected):
    assert requireWeekdays(raw) == expected


@pytest.mark.parametrize("raw", ["Tu/Oops", "Monday"])
def test_requireWeekdaysRejectsUnknownCodes(raw):
    with pytest.raises(ValueError, match="M/Tu/W/Th/F/Sa/Su"):
        requireWeekdays(raw)


def test_requireWeekdaysRejectsEmptyInput():
    with pytest.raises(ValueError, match="At least one day"):
        requireWeekdays("")


def test_requireLastHeldOnOrAfterFirstHeldAllowsEqualAndRejectsEarlier():
    requireLastHeldOnOrAfterFirstHeld(date(2027, 1, 12), date(2027, 1, 12))
    with pytest.raises(ValueError, match="cannot be before"):
        requireLastHeldOnOrAfterFirstHeld(date(2027, 1, 12), date(2027, 1, 11))


def test_addingOnceBlockedSlotRetriesAnEndTimeBeforeTheStartTime(monkeypatch, capsys):
    script_input(
        monkeypatch,
        [
            "1",  # Add Blocked Time Slot
            "2",  # Once
            "2027-01-12",  # Event Date
            "15:00",  # Start Time
            "13:00",  # End Time (rejected: before start)
            "15:30",  # End Time (accepted)
            "4",  # Cancel Without Saving
        ],
    )

    class Users:
        def fetchScheduleSlots(self, token):
            return []

    ProfileMenu(ConsoleIO(), SessionState(), Users(), None)._handle_manual_edit_schedule("token")

    output = capsys.readouterr().out
    assert "endTime must be after startTime" in output
    assert (
        "Cadence: once | First held: 2027-01-12 | Last held: 2027-01-12 | "
        "Days: Tu | Time: 03:00 PM - 03:30 PM" in output
    )


def test_addingWeeklyBlockedSlotRetriesALastHeldDateBeforeTheFirstHeldDate(monkeypatch, capsys):
    script_input(
        monkeypatch,
        [
            "1",  # Add Blocked Time Slot
            "1",  # Weekly
            "2027-01-12",  # First Held
            "2027-01-01",  # Last Held (rejected: before first held)
            "2027-04-29",  # Last Held (accepted)
            "Tu/Th",  # Days of Week
            "09:35",  # Start Time
            "10:50",  # End Time
            "4",  # Cancel Without Saving
        ],
    )

    class Users:
        def fetchScheduleSlots(self, token):
            return []

    ProfileMenu(ConsoleIO(), SessionState(), Users(), None)._handle_manual_edit_schedule("token")

    output = capsys.readouterr().out
    assert "Last held date cannot be before first held date" in output
    assert (
        "Cadence: weekly | First held: 2027-01-12 | Last held: 2027-04-29 | "
        "Days: Tu/Th | Time: 09:35 AM - 10:50 AM" in output
    )
