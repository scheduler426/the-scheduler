"""Basis-path unit tests for FR 3.1.1 through FR 3.1.5.

Tests added:
    FR 3.1.1: successful registration with hashing/persistence/email;
              duplicate-email rejection without persistence or email.
    FR 3.1.2: successful login creates a session; wrong password is rejected.
    FR 3.1.3: logout removes an active session; a missing session stays inactive.
    FR 3.1.4: profile update preserves credential/reminder fields; another
              account's email is rejected without saving.
    FR 3.1.5: registered-email reset sends a token; unknown-email requests
              do not generate or send a reset.

Existing coverage (not duplicated here): registration and profile flows,
login/logout controller responses, password-reset completion and validation,
and email delivery behavior are covered by tests/test_d1_4.py through
tests/test_d1_7.py and tests/test_fr1_5_unit.py.

Execution results:
    Targeted run: 10 passed in 0.15 seconds.
    Dedicated + existing FR 1-5 run: 101 passed in 7.71 seconds.
    Full suite: 495 passed in 45.75 seconds.

No production code was changed. No real SMTP, credentials, or external
services are used.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from scheduler.domain.user import User
from scheduler.domain.user_session import UserSession
from scheduler.infrastructure.password_hasher import PasswordHasher
from scheduler.infrastructure.session_manager import SessionManager
from scheduler.infrastructure.token_provider import TokenProvider
from scheduler.services.authentication_service import AuthenticationService
from scheduler.services.password_recovery_service import PasswordRecoveryService
from scheduler.services.user_service import UserService


# FR 3.1.1 - Create user account

def test_registerUser_success_hashes_saves_and_requests_confirmation_email():
    """Execution path: unique email and valid input successfully reach every save/email step."""
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = None
    mockRepo.save.return_value = 12
    savedUser = User(12, "ada@ilstu.edu", "hashed-secret", "Ada", "Lovelace")
    mockRepo.findById.return_value = savedUser
    mockHasher = Mock()
    mockHasher.hash.return_value = "hashed-secret"
    mockEmail = Mock()
    mockTemplates = Mock()
    mockTemplates.buildConfirmationEmail.return_value = "<p>Welcome Ada</p>"
    service = UserService(mockRepo, mockHasher, mockEmail, mockTemplates)

    result = service.registerUser(" Ada@ILSTU.edu ", "validpass12", "Ada", "Lovelace")

    assert result is savedUser
    mockHasher.hash.assert_called_once_with("validpass12")
    saved = mockRepo.save.call_args.args[0]
    assert isinstance(saved, User)
    assert (saved.email, saved.firstName, saved.lastName, saved.passwordHash) == (
        "ada@ilstu.edu",
        "Ada",
        "Lovelace",
        "hashed-secret",
    )
    mockTemplates.buildConfirmationEmail.assert_called_once_with("Ada", "ada@ilstu.edu")
    mockEmail.sendEmail.assert_called_once_with(
        "ada@ilstu.edu",
        "Your scheduler account",
        "<p>Welcome Ada</p>",
    )


def test_registerUser_duplicate_email_is_rejected_before_save_or_email():
    """Execution path: duplicate email exits after uniqueness validation."""
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = User(3, "ada@ilstu.edu", "hash", "Ada", "Lovelace")
    mockHasher = Mock()
    mockEmail = Mock()
    service = UserService(mockRepo, mockHasher, mockEmail, Mock())

    with pytest.raises(ValueError, match="already exists"):
        service.registerUser("Ada@ILSTU.edu", "validpass12", "Ada", "Lovelace")

    mockRepo.save.assert_not_called()
    mockHasher.hash.assert_not_called()
    mockEmail.sendEmail.assert_not_called()


# FR 3.1.2 - Log in

def test_login_valid_password_creates_and_returns_session():
    """Execution path: matching account and password create an authenticated session."""
    user = User(8, "ada@ilstu.edu", "stored-hash", "Ada", "Lovelace")
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = user
    mockHasher = Mock()
    mockHasher.verify.return_value = True
    mockSessions = Mock()
    session = UserSession(
        "session-8",
        8,
        "signed-token",
        datetime(2026, 1, 1, 10, 0),
        datetime(2026, 1, 1, 18, 0),
    )
    mockSessions.createSession.return_value = session
    service = AuthenticationService(mockRepo, mockSessions, mockHasher)

    result = service.login(" ada@ilstu.edu ", "validpass12")

    assert result is session
    mockRepo.findByEmail.assert_called_once_with("ada@ilstu.edu")
    mockHasher.verify.assert_called_once_with("validpass12", "stored-hash")
    mockSessions.createSession.assert_called_once_with(8)


def test_login_wrong_password_rejects_authentication_without_creating_session():
    """Execution path: known account with wrong password is rejected before session creation."""
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = User(8, "ada@ilstu.edu", "stored-hash", "Ada", "Lovelace")
    mockHasher = Mock()
    mockHasher.verify.return_value = False
    mockSessions = Mock()
    service = AuthenticationService(mockRepo, mockSessions, mockHasher)

    with pytest.raises(PermissionError, match="Invalid email or password"):
        service.login("ada@ilstu.edu", "wrongpass12")

    mockSessions.createSession.assert_not_called()


# FR 3.1.3 - Log out

def test_logout_active_session_is_removed():
    """Execution path: an active session is removed and is no longer active afterward."""
    sessions = SessionManager(TokenProvider("basis-path-secret"), timedelta(hours=1))
    session = sessions.createSession(15)

    assert sessions.isSessionActive(session.token) is True

    sessions.removeSession(session.token)

    assert sessions.isSessionActive(session.token) is False


def test_logout_missing_session_is_ignored_and_remains_inactive():
    """Execution path: logout is safe for a token that has no active session."""
    sessions = SessionManager(TokenProvider("basis-path-secret"))

    sessions.removeSession("missing-token")

    assert sessions.isSessionActive("missing-token") is False


# FR 3.1.4 - Update profile information

def test_updateProfile_success_preserves_password_hash_and_reminder_fields():
    """Execution path: profile fields are updated without overwriting credential/reminder data."""
    existing = User(
        21,
        "ada@ilstu.edu",
        "preserved-hash",
        "Ada",
        "Lovelace",
        allowEmailReminders=False,
        description="Original description",
    )
    mockRepo = Mock()
    mockRepo.findById.return_value = existing
    mockRepo.findByEmail.return_value = None
    service = UserService(mockRepo, Mock(), Mock(), Mock())

    service.updateProfileData(
        21,
        "Ada@ILSTU.edu",
        "Augusta",
        "Byron",
        "Updated description",
    )

    saved = mockRepo.save.call_args.args[0]
    assert (saved.userId, saved.email, saved.passwordHash) == (
        21,
        "ada@ilstu.edu",
        "preserved-hash",
    )
    assert (saved.firstName, saved.lastName, saved.description) == (
        "Augusta",
        "Byron",
        "Updated description",
    )
    assert saved.allowEmailReminders is False


def test_updateProfile_email_owned_by_another_account_is_rejected_without_save():
    """Execution path: uniqueness conflict prevents a partial or overwriting profile update."""
    existing = User(21, "ada@ilstu.edu", "hash", "Ada", "Lovelace")
    other = User(22, "grace@ilstu.edu", "other-hash", "Grace", "Hopper")
    mockRepo = Mock()
    mockRepo.findById.return_value = existing
    mockRepo.findByEmail.return_value = other
    service = UserService(mockRepo, Mock(), Mock(), Mock())

    with pytest.raises(ValueError, match="Email is already in use"):
        service.updateProfileData(21, "grace@ilstu.edu", "Ada", "Lovelace")

    mockRepo.save.assert_not_called()


# FR 3.1.5 - Recover password

def test_requestResetLink_registered_email_generates_and_requests_reset_email():
    """Execution path: registered email receives a reset token through the email template service."""
    user = User(31, "ada@ilstu.edu", "hash", "Ada", "Lovelace")
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = user
    mockTokens = Mock()
    mockTokens.generateToken.return_value = "signed-reset-token"
    mockEmail = Mock()
    mockTemplates = Mock()
    mockTemplates.buildResetEmail.return_value = "<p>Reset signed-reset-token</p>"
    service = PasswordRecoveryService(
        mockRepo,
        mockTokens,
        mockEmail,
        mockTemplates,
        Mock(),
    )

    service.requestResetLink(" Ada@ILSTU.edu ")

    mockRepo.findByEmail.assert_called_once_with("ada@ilstu.edu")
    mockTokens.generateToken.assert_called_once_with("reset:31")
    mockTemplates.buildResetEmail.assert_called_once_with("signed-reset-token")
    mockEmail.sendEmail.assert_called_once_with(
        "ada@ilstu.edu",
        "Reset your scheduler password",
        "<p>Reset signed-reset-token</p>",
    )


def test_requestResetLink_unknown_email_generates_and_sends_nothing():
    """Execution path: unknown email exits without token generation or notification."""
    mockRepo = Mock()
    mockRepo.findByEmail.return_value = None
    mockTokens = Mock()
    mockEmail = Mock()
    service = PasswordRecoveryService(
        mockRepo,
        mockTokens,
        mockEmail,
        Mock(),
        Mock(),
    )

    service.requestResetLink("nobody@ilstu.edu")

    mockTokens.generateToken.assert_not_called()
    mockEmail.sendEmail.assert_not_called()
