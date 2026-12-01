"""Creates, edits, lists, and deletes groups, and sends group meeting mail.

GroupRepository stores the group and records the creator as a member.
deleteGroup goes through GroupRepository, which also deletes that group's
polls, meetings, invitations, and members. Reminders, conflict notices, and
cancellations are sent from here. This service does not invite members or
open a poll.
"""

from __future__ import annotations

from typing import Optional

from scheduler.domain.group import Group
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.user import User
from scheduler.infrastructure.email_service import EmailService, MailDeliveryError
from scheduler.infrastructure.group_email_template_factory import GroupEmailTemplateFactory
from scheduler.infrastructure.scheduling_email_template_factory import SchedulingEmailTemplateFactory
from scheduler.repositories.group_repository import GroupRepository
from scheduler.repositories.scheduled_meeting_repository import ScheduledMeetingRepository
from scheduler.services.group_file_service import GroupFileService


class GroupService:
    """Group records for someone creating or listing them.

    createGroup saves the group, then adds userId as a member.
    modifyGroupDetails leaves a name or description unchanged when the
    caller passes None.
    """
    def __init__(
        self,
        groupRepo: GroupRepository,
        fileService: GroupFileService,
        emailService: EmailService | None = None,
        reminderTemplateFactory: GroupEmailTemplateFactory | None = None,
        meetingRepo: ScheduledMeetingRepository | None = None,
        retrievalService=None,
        conflictTemplateFactory: SchedulingEmailTemplateFactory | None = None,
    ):
        self._groupRepo = groupRepo
        self._fileService = fileService
        self._emailService = emailService
        self._reminderTemplateFactory = reminderTemplateFactory
        self._meetingRepo = meetingRepo
        self._retrievalService = retrievalService
        self._conflictTemplateFactory = conflictTemplateFactory

    def createGroup(self, userId: int, name: str, desc: str = "") -> Group:
        """Save the group, add the creator as a member, and return the stored group."""
        groupId = self._groupRepo.save(Group(None, name, desc))
        self._groupRepo.addMember(groupId, userId)
        return self._requireGroup(groupId)

    def modifyGroupDetails(self, groupId: int, name: Optional[str], desc: Optional[str], userId: int) -> None:
        """Update the name, the description, or both. None keeps the current value."""
        group = self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can edit this group")
        self._groupRepo.save(
            Group(
                groupId,
                group.groupName if name is None else name,
                group.description if desc is None else desc,
            )
        )

    def deleteGroup(self, groupId: int, userId: int) -> None:
        """Delete its files and then the group after checking membership."""
        group = self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can delete this group")
        self._fileService.removeGroupFiles(groupId, userId)
        self._groupRepo.delete(groupId)

    def getGroups(self, userId: int) -> list[Group]:
        return self._groupRepo.findAllByUserId(userId)

    def getMembers(self, groupId: int, userId: int) -> list[User]:
        """Return the group's members. Only a member may see them."""
        self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can see the member list")
        return self._groupRepo.findMembers(groupId)

    def dispatchManualReminder(
        self, groupId: int, targetUserIds: list[int], message: str, senderUserId: int | None = None
    ) -> None:
        """Email the chosen members who still allow reminders.

        senderUserId is checked only when it is given. Confirming or cancelling
        a meeting calls this without a sender, because those paths already
        checked membership.
        """
        if self._emailService is None or self._reminderTemplateFactory is None:
            raise RuntimeError("EmailService is required to send reminders")
        if not message or not message.strip():
            raise ValueError("Reminder message is required")
        group = self._requireGroup(groupId)
        if senderUserId is not None and not self._groupRepo.isMember(groupId, senderUserId):
            raise PermissionError("Only group members can send reminders")
        recipients = [
            member
            for member in self._groupRepo.findMembers(groupId)
            if member.userId in targetUserIds and member.allowEmailReminders
        ]
        if not recipients:
            return
        self._emailService.sendBulkEmail(
            [member.email for member in recipients],
            f"Reminder from {group.groupName}",
            self._reminderTemplateFactory.buildReminderEmail(group.groupName, message),
        )

    def dispatchManualConflictReport(self, userId: int, meetingId: int, reason: str) -> None:
        """Email the other members who allow reminders that this member has a conflict.

        The reason goes to everyone else in the meeting's group. Callers do not
        pick a subset: a conflict is about the meeting, not a private note.
        Nothing is stored.
        """
        if self._emailService is None or self._conflictTemplateFactory is None or self._retrievalService is None:
            raise RuntimeError("EmailService and meeting lookup are required to report a conflict")
        if not reason or not reason.strip():
            raise ValueError("A reason is required")
        meeting = self._retrievalService.getMeetingForUser(userId, meetingId)
        members = self._groupRepo.findMembers(meeting.groupId)
        reporter = next((member for member in members if member.userId == userId), None)
        if reporter is None:
            raise LookupError("Meeting not found")
        recipients = [member for member in members if member.userId != userId and member.allowEmailReminders]
        if not recipients:
            return
        self._emailService.sendBulkEmail(
            [member.email for member in recipients],
            "Schedule conflict reported",
            self._conflictTemplateFactory.buildConflictNoticeEmail(meeting, reporter, reason),
        )

    def cancelMeeting(self, meetingId: int, userId: int) -> None:
        """Cancel a meeting the user can see, then email the other members.

        findAllByUserId only returns meetings in the user's groups, so a
        meeting in another group is not found. The meeting is already cancelled
        if the notice email fails.
        """
        if self._meetingRepo is None:
            raise RuntimeError("ScheduledMeetingRepository is required to cancel a meeting")
        meeting = next(
            (
                item
                for item in self._meetingRepo.findAllByUserId(userId)
                if item.meetingId == meetingId and item.status == ScheduledMeeting.SCHEDULED
            ),
            None,
        )
        if meeting is None:
            raise LookupError("Meeting not found")
        meeting.cancelMeeting()
        self._meetingRepo.save(meeting)
        otherIds = [
            member.userId
            for member in self._groupRepo.findMembers(meeting.groupId)
            if member.userId != userId
        ]
        try:
            self.dispatchManualReminder(
                meeting.groupId, otherIds, f'"{meeting.meetingName}" has been cancelled.'
            )
        except MailDeliveryError:
            raise MailDeliveryError(f"Meeting {meetingId} was cancelled but the notice was not sent")

    def _requireGroup(self, groupId: int) -> Group:
        group = self._groupRepo.findById(groupId)
        if group is None:
            raise LookupError("Group not found")
        return group
