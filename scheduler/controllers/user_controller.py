"""Handles sign-up, profile updates, password changes, account deletion, and availability.

Registration needs no session; the other handlers require one. UserService
applies every rule, including the password check before deletion. After a
deletion, every session for that user is removed. Responses carry the
public user fields and never the password hash.
"""

from __future__ import annotations

from datetime import date, datetime

from scheduler.controllers.response import Response, respond
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.infrastructure.session_manager import SessionManager
from scheduler.services.authentication_service import AuthenticationService
from scheduler.services.user_service import UserService


class UserController:
    """Turns account requests into UserService calls and Responses."""
    def __init__(self, userService: UserService, authService: AuthenticationService, sessionManager: SessionManager):
        self._userService = userService
        self._authService = authService
        self._sessionManager = sessionManager

    def handleRegisterUser(self, request: dict) -> Response:
        return respond(lambda: self._publicUser(
            self._userService.registerUser(
                request.get("email"), request.get("password"), request.get("firstName", ""), request.get("lastName", "")
            )
        ))

    def handleGetProfile(self, request: dict) -> Response:
        return respond(lambda: self._getProfile(request))

    def handleUpdateProfile(self, request: dict) -> Response:
        return respond(lambda: self._updateProfile(request))

    def handleChangePassword(self, request: dict) -> Response:
        return respond(lambda: self._changePassword(request))

    def handleDeleteAccount(self, request: dict) -> Response:
        return respond(lambda: self._deleteAccount(request))

    def handleGetSchedule(self, request: dict) -> Response:
        return respond(lambda: self._getSchedule(request))

    def handleUpdateSchedule(self, request: dict) -> Response:
        return respond(lambda: self._updateSchedule(request))

    def handleAddScheduleSlots(self, request: dict) -> Response:
        return respond(lambda: self._addScheduleSlots(request))

    def handleUploadIcs(self, request: dict) -> Response:
        return respond(lambda: self._uploadIcs(request))

    def checkRegistrationEmail(self, email: str) -> str:
        """Return the stored form of a new account email, or raise ValueError.

        The menu calls this as soon as the email is typed. registerUser checks again.
        """
        return self._userService.prepareRegistrationEmail(email)

    def checkProfileEmail(self, token: str, email: str) -> str:
        """Return the stored form of a profile email for the signed-in user."""
        session = self._authService.requireSession(token)
        return self._userService.prepareProfileEmail(session.userId, email)

    def verifyPassword(self, request: dict) -> Response:
        return respond(lambda: self._verifyPassword(request))

    def fetchScheduleSlots(self, token: str) -> list[TimeSlot]:
        """Return the signed-in user's saved slots. Raises when the token is not active."""
        session = self._authService.requireSession(token)
        return self._userService.getAvailabilitySchedule(session.userId).retrieveAvailabilitySchedule()

    def _getProfile(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        return self._publicUser(self._userService.getUserById(session.userId))

    def _getSchedule(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        slots = self._userService.getAvailabilitySchedule(session.userId).retrieveAvailabilitySchedule()
        return {
            "slots": [
                {
                    "startTime": slot.startTime,
                    "endTime": slot.endTime,
                    "cadence": slot.cadence,
                    "groupId": slot.groupId,
                    "groupCadence": slot.groupCadence,
                }
                for slot in slots
            ]
        }

    def _updateSchedule(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        slots = self._parseSlots(request)
        self._userService.saveManualSchedule(session.userId, slots)

    def _addScheduleSlots(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        slots = self._parseSlots(request)
        self._userService.addBlockedScheduleSlots(session.userId, slots)

    def _parseSlots(self, request: dict) -> list[TimeSlot]:
        (rawSlots,) = self._required(request, "slots")
        if not isinstance(rawSlots, list):
            raise ValueError("slots must be a list")
        slots = []
        for slot in rawSlots:
            if not isinstance(slot, dict):
                raise ValueError("each slot must be an object")
            for key in ("startTime", "endTime", "cadence"):
                if slot.get(key) is None:
                    raise ValueError(f"{key} is required")
            repeatUntil = slot.get("repeatUntil")
            if isinstance(repeatUntil, str):
                try:
                    repeatUntil = date.fromisoformat(repeatUntil)
                except ValueError as exc:
                    raise ValueError("repeatUntil must be an ISO date") from exc
            elif isinstance(repeatUntil, datetime):
                repeatUntil = repeatUntil.date()
            slots.append(
                TimeSlot(
                    slot["startTime"],
                    slot["endTime"],
                    slot["cadence"],
                    slot.get("groupId"),
                    slot.get("groupCadence"),
                    repeatUntil,
                )
            )
        return slots

    def _uploadIcs(self, request: dict) -> str | None:
        session = self._authService.requireSession(request.get("token"))
        fileName, fileBytes = self._required(request, "fileName", "fileBytes")
        if not isinstance(fileBytes, bytes):
            raise ValueError("fileBytes must be bytes")
        warnings = self._userService.importIcsCalendar(session.userId, fileName, fileBytes)
        if warnings:
            return "Calendar imported. " + " ".join(warnings)
        return None

    def _changePassword(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        currentPassword, newPassword = self._required(request, "currentPassword", "newPassword")
        self._userService.changePassword(session.userId, currentPassword, newPassword)

    def _updateProfile(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        email, firstName, lastName = self._required(request, "email", "firstName", "lastName")
        description = request.get("description", "")
        self._userService.updateProfileData(session.userId, email, firstName, lastName, description)

    def _deleteAccount(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        (password,) = self._required(request, "password")
        self._userService.deleteUserAccount(session.userId, password)
        self._sessionManager.removeSessionsForUser(session.userId)

    def _verifyPassword(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        (currentPassword,) = self._required(request, "currentPassword")
        self._userService.verifyPassword(session.userId, currentPassword)

    @staticmethod
    def _required(request: dict, *keys: str) -> list:
        """Return the values for keys, raising ValueError for the first one that is missing."""
        for key in keys:
            if request.get(key) is None:
                raise ValueError(f"{key} is required")
        return [request[key] for key in keys]

    @staticmethod
    def _publicUser(user: User) -> dict:
        return {
            "userId": user.userId,
            "email": user.email,
            "firstName": user.firstName,
            "lastName": user.lastName,
            "allowEmailReminders": user.allowEmailReminders,
            "description": user.description,
        }
