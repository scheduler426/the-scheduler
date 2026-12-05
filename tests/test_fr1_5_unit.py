"""Dedicated unit-test contribution for FR-1 through FR-5.

Functional Requirements covered (see docs/Functional_Requirements.txt):
    FR-1 (3.1.1) Create user account
    FR-2 (3.1.2) Log in
    FR-3 (3.1.3) Log out
    FR-4 (3.1.4) Update profile information
    FR-5 (3.1.5) Recover password

Classes under test, with several non-trivial cases per class, isolated from
their collaborators with mocks/stubs (existing tests in test_d1_1..test_d1_7
cover the happy paths through a real DuckDB-backed Application, so the
cases below intentionally target boundary conditions and failure/exception
paths that are not already exercised there or anywhere else in tests/):
    scheduler.domain.user.User
    scheduler.domain.user_session.UserSession
    scheduler.repositories.user_repository.UserRepository
    scheduler.services.user_service.UserService
    scheduler.controllers.user_controller.UserController
    scheduler.services.authentication_service.AuthenticationService
    scheduler.controllers.auth_controller.AuthController
    scheduler.infrastructure.session_manager.SessionManager
    scheduler.infrastructure.token_provider.TokenProvider
    scheduler.infrastructure.password_hasher.PasswordHasher
    scheduler.services.password_recovery_service.PasswordRecoveryService
    scheduler.controllers.password_recovery_controller.PasswordRecoveryController
    scheduler.infrastructure.email_service.EmailService
    scheduler.infrastructure.auth_email_template_factory.AuthEmailTemplateFactory

No real SMTP/network client is ever contacted: every send path is mocked
with unittest.mock, and no API keys, credentials, or .env files are read.
"""

from __future__ import annotations

import re
import smtplib
from datetime import datetime, timedelta
from unittest.mock import MagicMock, Mock, patch

import pytest

from scheduler.controllers.auth_controller import AuthController
from scheduler.controllers.password_recovery_controller import PasswordRecoveryController
from scheduler.controllers.response import Response
from scheduler.controllers.user_controller import UserController
from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.domain.user_session import UserSession
from scheduler.infrastructure.auth_email_template_factory import AuthEmailTemplateFactory
from scheduler.infrastructure.database import Database
from scheduler.infrastructure.email_service import EmailService, MailDeliveryError
from scheduler.infrastructure.password_hasher import PasswordHasher
from scheduler.infrastructure.session_manager import SessionManager
from scheduler.infrastructure.token_provider import TokenProvider
from scheduler.repositories.user_repository import UserRepository
from scheduler.services.authentication_service import AuthenticationError, AuthenticationService
from scheduler.services.password_recovery_service import PasswordRecoveryService
from scheduler.services.user_service import UserService


class TestUserDomain:
    """FR-1 / FR-4: scheduler.domain.user.User."""

    def test_NoneDescriptionNormalizesToEmptyStringNotNone(self):
        theUser = User(1, "ada@ilstu.edu", "hash", "Ada", "Lovelace", description=None)
        assert theUser.description == ""
        assert theUser.description is not None

    def test_AllowEmailRemindersCanBeExplicitlySetToFalse(self):
        theUser = User(1, "ada@ilstu.edu", "hash", "Ada", "Lovelace", allowEmailReminders=False)
        assert theUser.allowEmailReminders is False

    def test_PropertiesAreReadOnlyAndRejectDirectAssignment(self):
        theUser = User(1, "ada@ilstu.edu", "hash", "Ada", "Lovelace")
        with pytest.raises(AttributeError):
            theUser.email = "other@ilstu.edu"


class TestUserSessionDomain:
    """FR-2: scheduler.domain.user_session.UserSession."""

    def test_SessionsForSameUserWithDifferentTokensAreNotEqual(self):
        now = datetime(2026, 1, 1, 12, 0)
        firstSession = UserSession("sid-1", 7, "token-a", now, now + timedelta(hours=8))
        secondSession = UserSession("sid-1", 7, "token-b", now, now + timedelta(hours=8))
        assert firstSession != secondSession

    def test_SessionsWithIdenticalFieldValuesAreEqualEvenAsSeparateInstances(self):
        now = datetime(2026, 1, 1, 12, 0)
        firstInstance = UserSession("sid-1", 7, "token-a", now, now + timedelta(hours=8))
        secondInstance = UserSession("sid-1", 7, "token-a", now, now + timedelta(hours=8))
        assert firstInstance == secondInstance
        assert firstInstance is not secondInstance

    def test_ConstructingASessionWithExpiryBeforeLoginTimeDoesNotRaise(self):
        now = datetime(2026, 1, 1, 12, 0)
        backwardsSession = UserSession("sid-2", 7, "token-b", now, now - timedelta(hours=1))
        assert backwardsSession.expiryTime < backwardsSession.loginTime


class TestUserRepository:
    """FR-1 / FR-4: scheduler.repositories.user_repository.UserRepository."""

    def test_DeleteRemovesDependentRowsBeforeTheUsersRowToAvoidForeignKeyViolations(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchone=Mock(return_value=None))
        repo = UserRepository(mockDb)

        repo.delete(42)

        executedTables = [call.args[0] for call in mockDb.sql.call_args_list]
        rosterIndex = next(i for i, sql in enumerate(executedTables) if "groupRoster" in sql)
        availabilityIndex = next(i for i, sql in enumerate(executedTables) if "availabilitySlots" in sql)
        votesIndex = next(i for i, sql in enumerate(executedTables) if "votes" in sql)
        usersIndex = next(i for i, sql in enumerate(executedTables) if "DELETE FROM users" in sql)
        assert rosterIndex < usersIndex
        assert availabilityIndex < usersIndex
        assert votesIndex < usersIndex

    def test_SaveIssuesInsertWhenUserIdIsNoneAndReturnsTheGeneratedId(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchone=Mock(return_value=(42,)))
        repo = UserRepository(mockDb)
        newUser = User(None, "ada@ilstu.edu", "hash", "Ada", "Lovelace")

        returnedId = repo.save(newUser)

        assert returnedId == 42
        executedQuery, boundParams = mockDb.sql.call_args.args
        assert "INSERT INTO users" in executedQuery
        assert boundParams == ["ada@ilstu.edu", "hash", "Ada", "Lovelace", True, ""]

    def test_SaveIssuesUpdateWhenUserIdIsProvidedAndReturnsTheSameId(self):
        mockDb = Mock(spec=Database)
        repo = UserRepository(mockDb)
        existingUser = User(7, "ada@ilstu.edu", "hash", "Ada", "Lovelace")

        returnedId = repo.save(existingUser)

        assert returnedId == 7
        executedQuery, boundParams = mockDb.sql.call_args.args
        assert "UPDATE users SET" in executedQuery
        assert boundParams[-1] == 7
        mockDb.sql.return_value.fetchone.assert_not_called()


class TestUserService:
    """FR-4: scheduler.services.user_service.UserService."""

    def test_GetAvailabilityScheduleRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.getAvailabilitySchedule(1)

    def test_SaveManualScheduleRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.saveManualSchedule(1, [])

    def test_AddBlockedScheduleSlotsRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.addBlockedScheduleSlots(1, [])

    def test_AddBlockedScheduleSlotsMergesWithExistingSlotsInsteadOfReplacingThem(self):
        existingSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        newSlot = TimeSlot(datetime(2026, 11, 5, 9, 0), datetime(2026, 11, 5, 10, 0), "once")
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(1, [existingSlot])
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=mockScheduleRepo,
        )

        service.addBlockedScheduleSlots(1, [newSlot])

        savedSchedule = mockScheduleRepo.save.call_args.args[0]
        savedSlots = savedSchedule.retrieveAvailabilitySchedule()
        assert savedSlots == [existingSlot, newSlot]

    def test_AddBlockedScheduleSlotsSkipsAnExactDuplicateOfAnExistingSlot(self):
        existingSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        duplicateSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(1, [existingSlot])
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=mockScheduleRepo,
        )

        service.addBlockedScheduleSlots(1, [duplicateSlot])

        savedSchedule = mockScheduleRepo.save.call_args.args[0]
        assert savedSchedule.retrieveAvailabilitySchedule() == [existingSlot]

    def test_ChangePasswordDoesNotPersistWhenCurrentPasswordIsWrong(self):
        mockUserRepo = Mock()
        mockUserRepo.findById.return_value = User(1, "ada@ilstu.edu", "stored-hash", "Ada", "Lovelace")
        mockHasher = Mock()
        mockHasher.verify.return_value = False
        service = UserService(mockUserRepo, mockHasher, Mock(), Mock())

        with pytest.raises(PermissionError, match="Password is incorrect"):
            service.changePassword(1, "wrong-current1", "newpass12")

        mockUserRepo.save.assert_not_called()

    def test_PrepareProfileEmailAllowsAUserToKeepTheirOwnCurrentEmail(self):
        mockUserRepo = Mock()
        mockUserRepo.findByEmail.return_value = User(1, "ada@ilstu.edu", "hash", "Ada", "Lovelace")
        service = UserService(mockUserRepo, Mock(), Mock(), Mock())

        result = service.prepareProfileEmail(1, "Ada@ILSTU.edu")

        assert result == "ada@ilstu.edu"


class TestUserController:
    """FR-4: scheduler.controllers.user_controller.UserController."""

    def test_CheckProfileEmailChecksSessionBeforeDelegatingToTheService(self):
        mockUserService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.side_effect = AuthenticationError("Session is not active")
        controller = UserController(mockUserService, mockAuthService, Mock())

        with pytest.raises(AuthenticationError):
            controller.checkProfileEmail("expired-token", "ada@ilstu.edu")

        mockAuthService.requireSession.assert_called_once_with("expired-token")
        mockUserService.prepareProfileEmail.assert_not_called()

    def test_HandleUpdateProfileDefaultsMissingDescriptionToEmptyString(self):
        mockUserService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=3)
        controller = UserController(mockUserService, mockAuthService, Mock())
        requestWithoutDescription = {
            "token": "tok",
            "email": "ada@ilstu.edu",
            "firstName": "Ada",
            "lastName": "Lovelace",
        }

        response = controller.handleUpdateProfile(requestWithoutDescription)

        assert response.status == Response.OK
        mockUserService.updateProfileData.assert_called_once_with(3, "ada@ilstu.edu", "Ada", "Lovelace", "")

    def test_VerifyPasswordWrapsAnIncorrectPasswordAsAForbiddenResponse(self):
        mockUserService = Mock()
        mockUserService.verifyPassword.side_effect = PermissionError("Password is incorrect")
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = UserController(mockUserService, mockAuthService, Mock())

        response = controller.verifyPassword({"token": "tok", "currentPassword": "wrong123"})

        assert response.status == Response.FORBIDDEN
        assert response.message == "Password is incorrect"
        mockUserService.verifyPassword.assert_called_once_with(1, "wrong123")


class TestAuthenticationService:
    """FR-2: scheduler.services.authentication_service.AuthenticationService."""

    def test_LoginWithUnknownEmailNeverCallsThePasswordHasher(self):
        mockUserRepo = Mock()
        mockUserRepo.findByEmail.return_value = None
        mockHasher = Mock()
        authService = AuthenticationService(mockUserRepo, Mock(), mockHasher)

        with pytest.raises(PermissionError, match="Invalid email or password"):
            authService.login("nobody@ilstu.edu", "whatever1")

        mockHasher.verify.assert_not_called()

    def test_LoginWithNoneEmailDoesNotRaiseAndLooksUpEmptyString(self):
        mockUserRepo = Mock()
        mockUserRepo.findByEmail.return_value = None
        authService = AuthenticationService(mockUserRepo, Mock(), Mock())

        with pytest.raises(PermissionError, match="Invalid email or password"):
            authService.login(None, "whatever1")

        mockUserRepo.findByEmail.assert_called_once_with("")

    def test_ValidateTokenDelegatesToSessionManagerIsSessionActive(self):
        mockSessionManager = Mock()
        mockSessionManager.isSessionActive.return_value = True
        authService = AuthenticationService(Mock(), mockSessionManager, Mock())

        assert authService.validateToken("some-token") is True
        mockSessionManager.isSessionActive.assert_called_once_with("some-token")


class TestAuthController:
    """FR-3: scheduler.controllers.auth_controller.AuthController."""

    def test_HandleLogoutNeverCallsLogoutWhenSessionIsAlreadyGone(self):
        mockAuthService = Mock()
        mockAuthService.requireSession.side_effect = AuthenticationError("Session is not active")
        controller = AuthController(mockAuthService)

        response = controller.handleLogout({"token": "stale-token"})

        assert response.status == Response.UNAUTHENTICATED
        assert response.message == "Session is not active"
        mockAuthService.logout.assert_not_called()

    def test_HandleLoginMapsEverySessionFieldToTheExpectedResponseKey(self):
        fakeSession = UserSession("sid-1", 5, "tok-abc", datetime(2026, 1, 1, 10, 0), datetime(2026, 1, 1, 18, 0))
        mockAuthService = Mock()
        mockAuthService.login.return_value = fakeSession
        controller = AuthController(mockAuthService)

        response = controller.handleLogin({"email": "ada@ilstu.edu", "password": "secret12"})

        assert response.status == Response.OK
        assert response.data == {
            "userSessionId": "sid-1",
            "userId": 5,
            "token": "tok-abc",
            "loginTime": fakeSession.loginTime,
            "expiryTime": fakeSession.expiryTime,
        }

    def test_HandleLogoutUsesTheSessionTokenReturnedByRequireSessionNotTheRawRequestValue(self):
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(token="normalized-token-xyz")
        controller = AuthController(mockAuthService)

        response = controller.handleLogout({"token": "raw-token-from-client"})

        assert response.status == Response.OK
        mockAuthService.requireSession.assert_called_once_with("raw-token-from-client")
        mockAuthService.logout.assert_called_once_with("normalized-token-xyz")


class TestSessionManager:
    """FR-2 / FR-3: scheduler.infrastructure.session_manager.SessionManager."""

    def test_ExtendSessionRaisesLookupErrorForATokenThatIsNotActive(self):
        manager = SessionManager(TokenProvider("secret"))
        with pytest.raises(LookupError, match="Session is not active"):
            manager.extendSession("never-issued-token", 60)

    def test_IsSessionActiveEvictsAnExpiredSessionFromMemory(self):
        manager = SessionManager(TokenProvider("secret"), sessionDuration=timedelta(seconds=-1))
        expiredSession = manager.createSession(9)

        assert manager.isSessionActive(expiredSession.token) is False
        assert manager.getSession(expiredSession.token) is None
        with pytest.raises(LookupError, match="Session is not active"):
            manager.extendSession(expiredSession.token, 60)

    def test_IsSessionActiveEvictsWhenTheTokenProviderRejectsTheToken(self):
        mockTokenProvider = Mock()
        mockTokenProvider.generateToken.return_value = "tok-1"
        mockTokenProvider.validateToken.return_value = False
        manager = SessionManager(mockTokenProvider)
        session = manager.createSession(9)

        assert manager.isSessionActive(session.token) is False
        assert manager.getSession(session.token) is None
        mockTokenProvider.validateToken.assert_called_with("tok-1")


class TestTokenProvider:
    """FR-2 / FR-5: scheduler.infrastructure.token_provider.TokenProvider."""

    def test_ConstructorRejectsAnEmptySecretKey(self):
        with pytest.raises(ValueError, match="secretKey is required"):
            TokenProvider("")

    def test_ValidateTokenRejectsAPayloadSwappedOntoAnotherTokensSignature(self):
        provider = TokenProvider("secret")
        legitimateToken = provider.generateToken("1")
        otherToken = provider.generateToken("2")
        _, legitimateSignature = legitimateToken.split(".")
        otherBody, _ = otherToken.split(".")
        forgedToken = f"{otherBody}.{legitimateSignature}"

        assert provider.validateToken(forgedToken) is False
        with pytest.raises(ValueError, match="Invalid or expired token"):
            provider.getPayload(forgedToken)

    def test_ExpiredTokenFailsValidationAndPayloadLookup(self):
        provider = TokenProvider("secret", tokenValidityInMs=-1000)
        expiredToken = provider.generateToken("42")

        assert provider.validateToken(expiredToken) is False
        with pytest.raises(ValueError, match="Invalid or expired token"):
            provider.getPayload(expiredToken)

    @pytest.mark.parametrize("malformedToken", ["", "no-dot-here", "a.b.c", None])
    def test_ValidateTokenReturnsFalseForMalformedOrNonStringTokensWithoutRaising(self, malformedToken):
        provider = TokenProvider("secret")
        assert provider.validateToken(malformedToken) is False


class TestPasswordHasher:
    """FR-1: scheduler.infrastructure.password_hasher.PasswordHasher."""

    def test_HashRejectsAnEmptyPassword(self):
        with pytest.raises(ValueError, match="Password cannot be empty"):
            PasswordHasher().hash("")

    def test_VerifyReturnsFalseInsteadOfRaisingForAMalformedStoredHash(self):
        assert PasswordHasher().verify("secret12", "not-a-valid-hash") is False

    def test_HashingTheSamePasswordTwiceProducesDifferentSaltedHashesThatBothVerify(self):
        hasher = PasswordHasher()
        firstHash = hasher.hash("secret12")
        secondHash = hasher.hash("secret12")

        assert firstHash != secondHash
        assert hasher.verify("secret12", firstHash) is True
        assert hasher.verify("secret12", secondHash) is True

    def test_VerifyUsesTheIterationCountStoredInTheHashEvenWhenTheInstanceDefaultChanged(self):
        lowIterationHasher = PasswordHasher(iterations=1000)
        storedHash = lowIterationHasher.hash("secret12")
        highIterationHasher = PasswordHasher(iterations=310_000)

        assert highIterationHasher.verify("secret12", storedHash) is True
        assert highIterationHasher.verify("wrongpass1", storedHash) is False


class TestPasswordRecoveryService:
    """FR-5: scheduler.services.password_recovery_service.PasswordRecoveryService."""

    def test_AssertResetTokenRaisesLookupErrorWhenTheUserWasDeletedAfterTheTokenWasIssued(self):
        mockTokenProvider = Mock()
        mockTokenProvider.getPayload.return_value = "reset:1"
        mockUserRepo = Mock()
        mockUserRepo.findById.return_value = None
        service = PasswordRecoveryService(mockUserRepo, mockTokenProvider, Mock(), Mock(), Mock())

        with pytest.raises(LookupError, match="User not found"):
            service.assertResetToken("some-token")

    def test_RequestResetLinkNeverQueriesTheRepositoryForAMalformedEmail(self):
        mockUserRepo = Mock()
        service = PasswordRecoveryService(mockUserRepo, Mock(), Mock(), Mock(), Mock())

        service.requestResetLink("nodomain@nodot")

        mockUserRepo.findByEmail.assert_not_called()

    def test_CompletePasswordResetPreservesProfileFieldsOtherThanThePasswordHash(self):
        mockTokenProvider = Mock()
        mockTokenProvider.getPayload.return_value = "reset:7"
        existingUser = User(
            7, "ada@ilstu.edu", "old-hash", "Ada", "Lovelace", allowEmailReminders=False, description="Loves algorithms"
        )
        mockUserRepo = Mock()
        mockUserRepo.findById.return_value = existingUser
        mockHasher = Mock()
        mockHasher.hash.return_value = "new-hash"
        service = PasswordRecoveryService(mockUserRepo, mockTokenProvider, Mock(), Mock(), mockHasher)

        service.completePasswordReset("some-token", "newpass12")

        savedUser = mockUserRepo.save.call_args.args[0]
        assert savedUser.passwordHash == "new-hash"
        assert savedUser.email == "ada@ilstu.edu"
        assert savedUser.firstName == "Ada"
        assert savedUser.lastName == "Lovelace"
        assert savedUser.allowEmailReminders is False
        assert savedUser.description == "Loves algorithms"


class TestPasswordRecoveryController:
    """FR-5: scheduler.controllers.password_recovery_controller.PasswordRecoveryController."""

    def test_CheckResetTokenPropagatesAnInvalidTokenErrorFromTheService(self):
        mockRecoveryService = Mock(spec=PasswordRecoveryService)
        mockRecoveryService.assertResetToken.side_effect = ValueError("Invalid or expired token")
        controller = PasswordRecoveryController(mockRecoveryService)

        with pytest.raises(ValueError, match="Invalid or expired token"):
            controller.checkResetToken("garbage")

        mockRecoveryService.assertResetToken.assert_called_once_with("garbage")

    def test_HandleForgotPasswordTreatsAnExplicitNoneEmailAsPresentAndDelegatesToTheService(self):
        mockRecoveryService = Mock(spec=PasswordRecoveryService)
        controller = PasswordRecoveryController(mockRecoveryService)

        response = controller.handleForgotPassword({"email": None})

        assert response.status == Response.OK
        assert response.message == PasswordRecoveryController.RESET_SENT_MESSAGE
        mockRecoveryService.requestResetLink.assert_called_once_with(None)

    def test_HandleResetPasswordMapsAServiceValueErrorToAnInvalidResponse(self):
        mockRecoveryService = Mock(spec=PasswordRecoveryService)
        mockRecoveryService.completePasswordReset.side_effect = ValueError(
            "Password must be at least 8 characters and include a letter and a digit"
        )
        controller = PasswordRecoveryController(mockRecoveryService)

        response = controller.handleResetPassword({"token": "tok", "newPassword": "short"})

        assert response.status == Response.INVALID
        assert "at least 8 characters" in response.message


class TestEmailService:
    """FR-5: scheduler.infrastructure.email_service.EmailService.

    SMTP is always mocked with unittest.mock.patch; nothing here opens a
    real socket, reads an .env file, or uses a real credential.
    """

    def test_SendEmailDeliversThePasswordResetBodyWithTheTokenIntactOverSmtp(self):
        token = "reset-token-AbC123+/=="
        resetBody = AuthEmailTemplateFactory().buildResetEmail(token)
        mockSmtpConnection = MagicMock()
        with patch("smtplib.SMTP") as mockSmtpClass:
            mockSmtpClass.return_value.__enter__.return_value = mockSmtpConnection
            EmailService(host="smtp.example.com", sender="noreply@ilstu.edu").sendEmail(
                "ada@ilstu.edu", "Reset your scheduler password", resetBody
            )

        sentMessage = mockSmtpConnection.send_message.call_args.args[0]
        assert sentMessage["To"] == "ada@ilstu.edu"
        assert sentMessage["Subject"] == "Reset your scheduler password"
        assert token in sentMessage.get_body(preferencelist=("plain",)).get_content()

    def test_SmtpAuthenticationFailureDuringPasswordResetEmailBecomesMailDeliveryError(self):
        mockSmtpConnection = MagicMock()
        mockSmtpConnection.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad credentials")
        with patch("smtplib.SMTP") as mockSmtpClass:
            mockSmtpClass.return_value.__enter__.return_value = mockSmtpConnection
            service = EmailService(
                host="smtp.example.com", sender="noreply@ilstu.edu", username="svc-account", password="wrong-secret"
            )
            with pytest.raises(MailDeliveryError, match="ada@ilstu.edu"):
                service.sendEmail("ada@ilstu.edu", "Reset your scheduler password", "Your reset code is abc123")

        mockSmtpConnection.starttls.assert_called_once()

    def test_SmtpConnectionRefusedDuringPasswordResetEmailBecomesMailDeliveryError(self):
        with patch("smtplib.SMTP") as mockSmtpClass:
            mockSmtpClass.side_effect = ConnectionRefusedError("connection refused")
            service = EmailService(host="smtp.example.com", sender="noreply@ilstu.edu")
            with pytest.raises(MailDeliveryError, match="ada@ilstu.edu"):
                service.sendEmail("ada@ilstu.edu", "Reset your scheduler password", "Your reset code is abc123")


class TestAuthEmailTemplateFactory:
    """FR-1 / FR-5: scheduler.infrastructure.auth_email_template_factory.AuthEmailTemplateFactory."""

    def test_BuildResetEmailEmbedsATokenWithSpecialCharactersVerbatim(self):
        tokenWithSpecialCharacters = "aB3-xyz_789+/=="
        text = AuthEmailTemplateFactory().buildResetEmail(tokenWithSpecialCharacters)
        assert tokenWithSpecialCharacters in text

    def test_BuildResetEmailProducesALineMatchingTheTokenExtractionRegexUsedElsewhereInTheSuite(self):
        token = "zx9Q-token"
        text = AuthEmailTemplateFactory().buildResetEmail(token)
        match = re.search(r"Your reset code is (\S+)", text)
        assert match is not None
        assert match.group(1) == token
