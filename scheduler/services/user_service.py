"""Creates an account, updates its profile, changes its password, deletes it, and stores availability.

UserRepository stores the user. PasswordHasher hashes the password on
register and checks it before delete. deleteUserAccount then asks the
repository to delete; roster, availability, and vote cleanup is in
UserRepository.delete. registerUser sends a confirmation email through
EmailService. This service does not log the user in.
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.calendar_parser import CalendarParser
from scheduler.domain.external_calendar_file import ExternalCalendarFile
from scheduler.domain.field_rules import normalizeIlstuEmail, requirePassword, requirePersonName, validateProfileDescription
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.infrastructure.auth_email_template_factory import AuthEmailTemplateFactory
from scheduler.infrastructure.email_service import EmailService, MailDeliveryError
from scheduler.infrastructure.password_hasher import PasswordHasher
from scheduler.repositories.availability_schedule_repository import AvailabilityScheduleRepository
from scheduler.repositories.user_repository import UserRepository


class UserService:
    """Registration, profile edits, password changes, and account deletion.

    Email is stored in lower case, must end with @ilstu.edu, and a duplicate
    email is rejected. A profile update changes the email and name and keeps
    the current password hash and reminder flag.
    """
    def __init__(
        self,
        userRepo: UserRepository,
        hasher: PasswordHasher,
        emailService: EmailService,
        templateFactory: AuthEmailTemplateFactory,
        scheduleRepo: AvailabilityScheduleRepository | None = None,
        parser: CalendarParser | None = None,
    ):
        self._userRepo = userRepo
        self._hasher = hasher
        self._emailService = emailService
        self._templateFactory = templateFactory
        self._scheduleRepo = scheduleRepo
        self._parser = parser

    def registerUser(self, email: str, password: str, firstName: str, lastName: str) -> User:
        """Store a new user, email a confirmation, and return the saved row. The password is stored as a hash.

        If the confirmation cannot be sent, the account is kept and MailDeliveryError is raised.
        """
        email = normalizeIlstuEmail(email)
        firstName = requirePersonName(firstName, "First name")
        lastName = requirePersonName(lastName, "Last name")
        self._ensureNewEmail(email)
        requirePassword(password)
        userId = self._userRepo.save(User(None, email, self._hasher.hash(password), firstName.strip(), lastName.strip()))
        user = self._requireUser(userId)
        try:
            self._emailService.sendEmail(
                user.email,
                "Your scheduler account",
                self._templateFactory.buildConfirmationEmail(user.firstName, user.email),
            )
        except MailDeliveryError as error:
            raise MailDeliveryError(f"Account {userId} was created but the confirmation email was not sent") from error
        return user

    def updateProfileData(self, userId: int, email: str, firstName: str, lastName: str, description: str = "") -> None:
        """Change the user's email, name, and bio. Raises when that email belongs to someone else."""
        user = self._requireUser(userId)
        email = self.prepareProfileEmail(userId, email)
        validated_description = validateProfileDescription(description)
        self._userRepo.save(
            User(
                userId,
                email,
                user.passwordHash,
                firstName.strip(),
                lastName.strip(),
                user.allowEmailReminders,
                validated_description,
            )
        )

    def changePassword(self, userId: int, currentPassword: str, newPassword: str) -> None:
        """Replace the password hash after the current password matches."""
        user = self._requireUser(userId)
        if not self._hasher.verify(currentPassword, user.passwordHash):
            raise PermissionError("Password is incorrect")
        requirePassword(newPassword)
        self._userRepo.save(
            User(
                userId,
                user.email,
                self._hasher.hash(newPassword),
                user.firstName,
                user.lastName,
                user.allowEmailReminders,
                user.description,
            )
        )

    def getUserById(self, userId: int) -> User:
        """Return the account, or raise LookupError when it does not exist."""
        return self._requireUser(userId)

    def getAvailabilitySchedule(self, userId: int) -> AvailabilitySchedule:
        """Return the user's saved blocked slots. An unknown user still gets an empty schedule."""
        if self._scheduleRepo is None:
            raise RuntimeError("AvailabilityScheduleRepository is required to read a schedule")
        return self._scheduleRepo.findByUserId(userId)

    def getUserAvailability(self, userId: int) -> AvailabilitySchedule:
        """Same schedule as getAvailabilitySchedule. Kept so existing callers do not change."""
        return self.getAvailabilitySchedule(userId)

    def saveManualSchedule(self, userId: int, slots: Iterable[TimeSlot]) -> None:
        """Replace the user's blocked slots with slots."""
        if self._scheduleRepo is None:
            raise RuntimeError("AvailabilityScheduleRepository is required to save a schedule")
        self._scheduleRepo.save(AvailabilitySchedule(userId, slots))

    def addBlockedScheduleSlots(self, userId: int, newSlots: Iterable[TimeSlot]) -> None:
        """Add newSlots (blocked/unavailable time) to the user's existing schedule instead of replacing it.

        A new slot identical to one already saved (same start, end, cadence,
        and event group) is skipped rather than stored twice.
        """
        if self._scheduleRepo is None:
            raise RuntimeError("AvailabilityScheduleRepository is required to save a schedule")
        existingSlots = self._scheduleRepo.findByUserId(userId).retrieveAvailabilitySchedule()
        mergedSlots = list(existingSlots)
        seenKeys = {self._slotKey(slot) for slot in existingSlots}
        for slot in newSlots:
            key = self._slotKey(slot)
            if key in seenKeys:
                continue
            seenKeys.add(key)
            mergedSlots.append(slot)
        self._scheduleRepo.save(AvailabilitySchedule(userId, mergedSlots))

    @staticmethod
    def _slotKey(slot: TimeSlot) -> tuple:
        return (slot.startTime, slot.endTime, slot.cadence, slot.groupId, slot.groupCadence)

    def importIcsCalendar(self, userId: int, fileName: str, rawFileBytes: bytes) -> list[str]:
        """Add the events in a calendar file to the user's existing schedule.

        fileName is kept with the bytes so the stored file has a name. Nothing
        is saved when the bytes are not a calendar, and the existing schedule
        is left untouched. Imported events are merged with (not substituted
        for) the slots already saved; an event identical to one already saved
        is not stored twice. Returns warnings for any events the parser
        skipped (such as ones missing an end time) so the caller can report a
        partial import instead of a silent one.
        """
        if self._scheduleRepo is None or self._parser is None:
            raise RuntimeError("A schedule repository and calendar parser are required to import a calendar")
        file = ExternalCalendarFile(fileName, len(rawFileBytes), rawFileBytes, datetime.now())
        if not self._parser.validateFormat(file.fileContent):
            raise ValueError("The file is not a valid calendar")
        slots = self._parser.parseToSlots(file.fileContent)
        self.addBlockedScheduleSlots(userId, slots)
        return list(getattr(self._parser, "importWarnings", []))

    def deleteUserAccount(self, userId: int, password: str) -> None:
        """Delete the account after the password matches. Open sessions are left in place."""
        user = self._requireUser(userId)
        if not self._hasher.verify(password, user.passwordHash):
            raise PermissionError("Password is incorrect")
        self._userRepo.delete(userId)

    def prepareRegistrationEmail(self, email: str) -> str:
        """Return the stored form of a new account email.

        Rejects a malformed address and one that already has an account.
        registerUser checks again when the account is saved.
        """
        email = normalizeIlstuEmail(email)
        self._ensureNewEmail(email)
        return email

    def prepareProfileEmail(self, userId: int, email: str) -> str:
        """Return the stored form of a profile email.

        The address may already belong to userId. Another account's address is rejected.
        """
        email = normalizeIlstuEmail(email)
        owner = self._userRepo.findByEmail(email)
        if owner is not None and owner.userId != userId:
            raise ValueError("Email is already in use by another account")
        return email

    def verifyPassword(self, userId: int, currentPassword: str) -> None:
        """Verify the user's password. Raises PermissionError if incorrect."""
        user = self._requireUser(userId)
        if not self._hasher.verify(currentPassword, user.passwordHash):
            raise PermissionError("Password is incorrect")

    def _ensureNewEmail(self, email: str) -> None:
        if self._userRepo.findByEmail(email) is not None:
            raise ValueError("An account with this email already exists")

    def _requireUser(self, userId: int) -> User:
        user = self._userRepo.findById(userId)
        if user is None:
            raise LookupError("User not found")
        return user
