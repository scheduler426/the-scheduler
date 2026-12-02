# Lists a user's meetings, shares or exports them, and sends due reminders.

from __future__ import annotations

from datetime import datetime

from scheduler.domain.notification import Notification
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.infrastructure.email_service import EmailService, MailDeliveryError
from scheduler.infrastructure.ics_exporter import IcsExporter
from scheduler.repositories.notification_repository import NotificationRepository
from scheduler.repositories.scheduled_meeting_repository import ScheduledMeetingRepository
from scheduler.repositories.user_repository import UserRepository


class MeetingRetrievalService:
    def __init__(
        self,
        meetingRepo: ScheduledMeetingRepository,
        emailService: EmailService | None,
        icsExporter: IcsExporter | None,
        notificationRepo: NotificationRepository | None = None,
        userRepo: UserRepository | None = None,
    ):
        self._meetingRepo = meetingRepo
        self._emailService = emailService
        self._icsExporter = icsExporter
        self._notificationRepo = notificationRepo
        self._userRepo = userRepo

    # findAllByUserId includes cancelled meetings, so keep only the scheduled ones
    def getUserMeetings(self, userId: int) -> list[ScheduledMeeting]:
        return [
            meeting
            for meeting in self._meetingRepo.findAllByUserId(userId)
            if meeting.status == ScheduledMeeting.SCHEDULED
        ]

    # Look in the user's own meetings, so a cancelled meeting or another group's meeting is not found
    def getMeetingForUser(self, userId: int, meetingId: int) -> ScheduledMeeting:
        for meeting in self.getUserMeetings(userId):
            if meeting.meetingId == meetingId:
                return meeting
        raise LookupError("Meeting not found")
    
    # Email the user's whole meeting schedule, as one .ics file, to any address. Nothing is stored.
    def shareUserMeetings(self, userId: int, recipientEmail: str) -> None:
        meetings = self.getUserMeetings(userId)
        if not meetings:
            raise ValueError("There is no active meeting to share")
        self._sendMeetings(recipientEmail, meetings, f"{len(meetings)} meetings are attached.")

    def shareMeeting(self, userId: int, meetingId: int, recipientEmail: str) -> None:
        """Email one of the user's scheduled meetings as an .ics file."""
        meeting = self.getMeetingForUser(userId, meetingId)
        self._sendMeetings(recipientEmail, [meeting], f'"{meeting.meetingName}" is attached.')

    def exportMeetingToIcs(self, userId: int, meetingId: int) -> bytes:
        """Return one scheduled meeting as .ics bytes. A cancelled meeting is not found."""
        if self._icsExporter is None:
            raise RuntimeError("IcsExporter is required to export a meeting")
        return self._icsExporter.exportMeetingToIcs(self.getMeetingForUser(userId, meetingId))

    def setMeetingReminder(self, userId: int, meetingId: int, sendAt: datetime) -> int:
        """Store a reminder for one scheduled meeting and return its id."""
        if self._notificationRepo is None:
            raise RuntimeError("NotificationRepository is required to set a reminder")
        meeting = self.getMeetingForUser(userId, meetingId)
        if sendAt <= datetime.now():
            raise ValueError("Reminder time must be in the future")
        notification = Notification(None, meeting.groupId, userId, meetingId, "", sendAt, Notification.SCHEDULED)
        slots = meeting.scheduledSlots
        text = f'Reminder: "{meeting.meetingName}"'
        if slots:
            text += f" starts {slots[0].startTime}"
        notification.setMessage(text)
        return self._notificationRepo.save(notification)

    def processDueReminders(self, now: datetime) -> int:
        """Send reminders whose time has come. A failed send stays scheduled. Returns how many were closed."""
        if self._notificationRepo is None or self._userRepo is None or self._emailService is None:
            raise RuntimeError("Notification storage, users, and email are required to send reminders")
        closed = 0
        for notification in self._notificationRepo.findDue(now):
            user = self._userRepo.findById(notification.userId)
            meetingStillOn = any(
                meeting.meetingId == notification.meetingId and meeting.status == ScheduledMeeting.SCHEDULED
                for meeting in self._meetingRepo.findAllByUserId(notification.userId)
            )
            if user is None or not user.allowEmailReminders or not meetingStillOn:
                notification.markSent()
                self._notificationRepo.save(notification)
                closed += 1
                continue
            try:
                self._emailService.sendEmail(user.email, "Meeting reminder", notification.message)
            except MailDeliveryError:
                continue
            notification.markSent()
            self._notificationRepo.save(notification)
            closed += 1
        return closed

    def _sendMeetings(self, recipientEmail: str, meetings: list[ScheduledMeeting], body: str) -> None:
        if self._emailService is None or self._icsExporter is None:
            raise RuntimeError("EmailService and IcsExporter are required to share meetings")
        local, at, domain = (recipientEmail or "").partition("@")
        if not local or not at or "." not in domain:
            raise ValueError("A valid email address is required")
        self._emailService.sendEmailWithAttachment(
            recipientEmail,
            "Shared meeting schedule",
            body,
            "meetings.ics",
            self._icsExporter.exportMeetingsToIcs(meetings),
        )