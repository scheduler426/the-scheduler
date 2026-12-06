# Entry point for listing, exporting, sharing, and reminding about meetings.

from __future__ import annotations

from datetime import datetime

from scheduler.controllers.response import Response, respond
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.services.authentication_service import AuthenticationService
from scheduler.services.meeting_retrieval_service import MeetingRetrievalService


class MeetingController:
    def __init__(self, retrievalService: MeetingRetrievalService, authService: AuthenticationService):
        self._retrievalService = retrievalService
        self._authService = authService

    def handleGetMyMeetings(self, request: dict) -> Response:
        return respond(lambda: self._getMyMeetings(request))

    def handleExportIcs(self, request: dict) -> Response:
        return respond(lambda: self._exportIcs(request))

    def handleShareMeeting(self, request: dict) -> Response:
        return respond(lambda: self._shareMeeting(request))

    def handleShareAllMeetings(self, request: dict) -> Response:
        return respond(lambda: self._shareAllMeetings(request))

    def handleShareMeetings(self, request: dict) -> Response:
        """Same result as handleShareAllMeetings. Kept for callers that already use this name."""
        return self.handleShareAllMeetings(request)

    def handleSetReminder(self, request: dict) -> Response:
        return respond(lambda: self._setReminder(request))

    def fetchUserMeetings(self, token: str) -> list[ScheduledMeeting]:
        """Return the signed-in user's meetings that are still on."""
        session = self._authService.requireSession(token)
        return self._retrievalService.getUserMeetings(session.userId)

    def _getMyMeetings(self, request: dict) -> list[dict]:
        session = self._authService.requireSession(request.get("token"))
        return [self._meetingData(meeting) for meeting in self._retrievalService.getUserMeetings(session.userId)]

    def _exportIcs(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        (meetingId,) = self._required(request, "meetingId")
        return {
            "fileName": f"meeting-{meetingId}.ics",
            "content": self._retrievalService.exportMeetingToIcs(session.userId, meetingId),
        }

    def _shareMeeting(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        meetingId, email = self._required(request, "meetingId", "email")
        self._retrievalService.shareMeeting(session.userId, meetingId, email)

    def _shareAllMeetings(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        (email,) = self._required(request, "email")
        self._retrievalService.shareUserMeetings(session.userId, email)

    def _setReminder(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        meetingId, sendAt = self._required(request, "meetingId", "sendAt")
        if not isinstance(sendAt, datetime):
            raise ValueError("sendAt must be a datetime")
        if sendAt.tzinfo is not None:
            raise ValueError("sendAt must not have a timezone")
        notificationId = self._retrievalService.setMeetingReminder(session.userId, meetingId, sendAt)
        return {"notificationId": notificationId, "meetingId": meetingId, "sendAt": sendAt}

    @staticmethod
    def _meetingData(meeting: ScheduledMeeting) -> dict:
        return {
            "meetingId": meeting.meetingId,
            "groupId": meeting.groupId,
            "meetingName": meeting.meetingName,
            "status": meeting.status,
            "scheduledSlots": [
                {"startTime": slot.startTime, "endTime": slot.endTime, "cadence": slot.cadence,
                 **({"repeatUntil": slot.repeatUntil} if slot.repeatUntil else {})}
                for slot in meeting.scheduledSlots
            ],
        }

    @staticmethod
    def _required(request: dict, *keys: str) -> list:
        for key in keys:
            if request.get(key) is None:
                raise ValueError(f"{key} is required")
        return [request[key] for key in keys]
