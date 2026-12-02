"""Builds polls, records votes, and confirms one suggestion as a meeting.

MeetingGenerator scores covered times. AvailabilityScheduleRepository loads
every member's schedule. MeetingPollRepository saves the poll.
generateSuggestions deletes the group's active poll first. Votes and the
final meeting are stored here too. The notice email goes through GroupService.
"""

from __future__ import annotations

from scheduler.domain.meeting_generator import MeetingGenerator
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.user import User
from scheduler.domain.vote import Vote
from scheduler.infrastructure.email_service import MailDeliveryError
from scheduler.repositories.availability_schedule_repository import AvailabilityScheduleRepository
from scheduler.repositories.group_repository import GroupRepository
from scheduler.repositories.meeting_poll_repository import MeetingPollRepository
from scheduler.repositories.scheduled_meeting_repository import ScheduledMeetingRepository
from scheduler.repositories.vote_repository import VoteRepository
from scheduler.services.group_service import GroupService

# Turns what the user typed into the stored value
_PREFERENCES = {
    "yes": "yes",
    "if need be": "maybe",
    "maybe": "maybe",
    "can't make it": "no",
    "no": "no",
}


class MeetingSuggestionService:
    """Replaces the active poll with suggestions for the given constraints.

    constraints are passed to MeetingGenerator.setMeetingConstraints. If no
    member's availability covers a candidate, generateSuggestions raises
    after the previous poll has already been deleted.
    """
    def __init__(
        self,
        generator: MeetingGenerator,
        pollRepo: MeetingPollRepository,
        scheduleRepo: AvailabilityScheduleRepository,
        groupRepo: GroupRepository,
        voteRepo: VoteRepository | None = None,
        meetingRepo: ScheduledMeetingRepository | None = None,
        groupService: GroupService | None = None,
    ):
        self._generator = generator
        self._pollRepo = pollRepo
        self._scheduleRepo = scheduleRepo
        self._groupRepo = groupRepo
        self._voteRepo = voteRepo
        self._meetingRepo = meetingRepo
        self._groupService = groupService

    def generateSuggestions(self, groupId: int, constraints: dict, userId: int) -> MeetingPoll:
        """Delete the active poll, then save a new one built from the members' schedules."""
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can generate suggestions")
        self.resetActivePoll(groupId, userId)
        self._generator.setMeetingConstraints(**constraints)
        slots = self._generator.generateMeetingSuggestions(self._scheduleRepo.findAllByGroupId(groupId))
        if not slots:
            raise ValueError("No member availability matches the requested constraints")
        pollId = self._pollRepo.save(self._generator.createMeetingPoll(slots, groupId))
        return self._pollRepo.findById(pollId)

    def resetActivePoll(self, groupId: int, userId: int) -> None:
        """Delete the group's active poll, if any, and clear the generator's suggestions."""
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can reset suggestions")
        poll = self._pollRepo.findActiveByGroupId(groupId)
        if poll is not None:
            self._pollRepo.delete(poll)
        self._generator.resetMeetingSuggestions()

    def findActivePoll(self, groupId: int, userId: int) -> MeetingPoll | None:
        """Return the group's open poll, or None when there is not one."""
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can view this poll")
        return self._pollRepo.findActiveByGroupId(groupId)

    def castVote(self, userId: int, pollId: int, suggestionId: int, preference: str) -> Vote:
        """Store one preference on one suggestion. A second vote from the same user replaces the first."""
        if self._voteRepo is None:
            raise RuntimeError("VoteRepository is required to cast a vote")
        stored = _PREFERENCES.get(str(preference).strip().lower())
        if stored is None:
            raise ValueError("Vote must be Yes, If need be, or Can't make it")
        poll = self._pollRepo.findById(pollId)
        if poll is None:
            raise LookupError("Poll not found")
        if not self._groupRepo.isMember(poll.groupId, userId):
            raise PermissionError("Only group members can vote in this poll")
        vote = self._voteRepo.findByPollUserAndSuggestion(pollId, userId, suggestionId)
        if vote is None:
            vote = Vote(None, pollId, userId, suggestionId, stored)
        else:
            vote.changeVote(suggestionId, stored)
        vote.submitVote(poll)
        self._voteRepo.save(vote)
        return vote

    def getUnvotedMembers(self, groupId: int, userId: int) -> list[User]:
        """Return members who have not voted on the group's active poll."""
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can view this poll")
        poll = self._pollRepo.findActiveByGroupId(groupId)
        if poll is None:
            raise LookupError("This group has no active poll")
        voted = set(poll.alreadyVoted)
        return [member for member in self._groupRepo.findMembers(groupId) if member.userId not in voted]

    def getPollStatus(self, groupId: int, userId: int) -> MeetingPoll:
        """Return the group's active poll, including its tally."""
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can view this poll")
        poll = self._pollRepo.findActiveByGroupId(groupId)
        if poll is None:
            raise LookupError("This group has no active poll")
        return poll

    def getPollById(self, pollId: int, userId: int) -> MeetingPoll:
        """Return one poll when the user is a member of its group."""
        poll = self._pollRepo.findById(pollId)
        if poll is None:
            raise LookupError("Poll not found")
        if not self._groupRepo.isMember(poll.groupId, userId):
            raise PermissionError("Only group members can view this poll")
        return poll

    def confirmFinalTime(
        self, groupId: int, suggestionId: int | None, userId: int, meetingName: str = "Group meeting"
    ) -> ScheduledMeeting:
        """Save the chosen slot as a meeting, close the poll, and email the group.

        With no suggestionId, the highest tally wins. A tie goes to the earlier
        start. The meeting stays saved when the notice email fails.
        """
        if self._meetingRepo is None or self._groupService is None:
            raise RuntimeError("A meeting repository and GroupService are required to confirm a meeting")
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can confirm a meeting")
        poll = self._pollRepo.findActiveByGroupId(groupId)
        if poll is None:
            raise LookupError("This group has no active poll")
        suggestions = poll.suggestions
        if suggestionId is None:
            tally = poll.voteTally
            best = max(
                suggestions,
                key=lambda sid: (tally.get(sid, 0), -suggestions[sid].startTime.timestamp()),
            )
            if tally.get(best, 0) == 0:
                raise ValueError("No suggestion has a yes or maybe vote")
            suggestionId = best
        if suggestionId not in suggestions:
            raise LookupError(f"Suggestion {suggestionId} does not exist in this poll")
        slot = suggestions[suggestionId]
        meetingId = self._meetingRepo.save(ScheduledMeeting(None, groupId, meetingName, [slot]))
        self._pollRepo.save(MeetingPoll(poll.pollId, groupId, poll.closesAt, False, suggestions))
        meeting = ScheduledMeeting(meetingId, groupId, meetingName, [slot])
        memberIds = [member.userId for member in self._groupRepo.findMembers(groupId)]
        message = f'"{meetingName}" is set for {slot.startTime} to {slot.endTime} ({slot.cadence}).'
        try:
            self._groupService.dispatchManualReminder(groupId, memberIds, message)
        except MailDeliveryError:
            raise MailDeliveryError(f"Meeting {meetingId} was saved but the notice was not sent")
        return meeting
