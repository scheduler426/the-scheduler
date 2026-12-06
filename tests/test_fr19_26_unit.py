"""Class-level tests for functional requirements 3.1.19 through 3.1.26.

Collaborators are mocked so these cases focus on voting, poll status/reset,
finalization, retrieval/export, conflict notices, and manual reminders.
The existing test_d3_* files cover the main DuckDB-backed flows.
"""

from datetime import datetime, timedelta
from unittest.mock import Mock, call

import pytest

from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.meeting_controller import MeetingController
from scheduler.controllers.response import Response
from scheduler.controllers.scheduling_controller import SchedulingController
from scheduler.domain.group import Group
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.domain.vote import Vote
from scheduler.infrastructure.database import Database
from scheduler.infrastructure.ics_exporter import IcsExporter
from scheduler.repositories.meeting_poll_repository import MeetingPollRepository
from scheduler.repositories.vote_repository import VoteRepository
from scheduler.services.group_service import GroupService
from scheduler.services.meeting_retrieval_service import MeetingRetrievalService
from scheduler.services.meeting_suggestion_service import MeetingSuggestionService


def slot(hour=15):
    return TimeSlot(datetime(2026, 11, 2, hour), datetime(2026, 11, 2, hour + 1))


def poll(votes=None, active=True, closes_at=None):
    return MeetingPoll(
        7, 4, closes_at or datetime.now() + timedelta(days=1), active,
        {1: slot(15), 2: slot(17)}, votes,
    )


def member(user_id, reminders=True):
    return User(user_id, f"user{user_id}@ilstu.edu", "hash", "Test", f"User{user_id}", reminders)


def suggestion_service(active_poll=None, members=None):
    generator, polls, schedules, groups, votes, meetings, mail = (Mock() for _ in range(7))
    groups.isMember.return_value = True
    groups.findMembers.return_value = members or [member(1), member(2), member(3)]
    polls.findActiveByGroupId.return_value = active_poll
    polls.findById.return_value = active_poll
    meetings.save.return_value = 12
    service = MeetingSuggestionService(generator, polls, schedules, groups, votes, meetings, mail)
    return service, generator, polls, groups, votes, meetings, mail


class TestVoteDomain:
    """3.1.19 Vote on meeting suggestions: Vote."""

    def test_SubmitRejectsAnExpiredPollAtTheCloseBoundary(self):
        vote = Vote(None, 7, 1, 1, "yes")
        with pytest.raises(ValueError, match="closed"):
            vote.submitVote(poll(closes_at=datetime.now()))

    def test_ChangingToAnInvalidPreferenceKeepsTheOriginalVote(self):
        vote = Vote(9, 7, 1, 1, "yes")
        with pytest.raises(ValueError, match="votePreference"):
            vote.changeVote(2, "unsure")
        assert (vote.suggestionId, vote.votePreference) == (1, "yes")


class TestMeetingPollDomain:
    """3.1.19–3.1.20 Vote tally and voter status: MeetingPoll."""

    def test_TallyWeightsPreferencesAndTracksVotersEvenWhenTheyVoteNo(self):
        votes = [Vote(1, 7, 1, 1, "yes"), Vote(2, 7, 2, 1, "maybe"), Vote(3, 7, 3, 2, "no")]
        current = poll(votes)
        assert current.voteTally == {1: 1.5, 2: 0.0}
        assert current.alreadyVoted == [1, 2, 3]


class TestMeetingSuggestionService:
    """3.1.19–3.1.22 Voting, status, reset, and finalization."""

    @pytest.mark.parametrize("label, stored", [("Yes", "yes"), ("If need be", "maybe"), ("Can't make it", "no")])
    def test_CastVoteStoresEachDisplayedPreference(self, label, stored):
        service, _, _, _, votes, _, _ = suggestion_service(poll())
        votes.findByPollUserAndSuggestion.return_value = None
        result = service.castVote(1, 7, 2, label)
        assert (result.userId, result.suggestionId, result.votePreference) == (1, 2, stored)
        votes.save.assert_called_once_with(result)

    def test_ClosedPollDoesNotSaveAVote(self):
        service, _, _, _, votes, _, _ = suggestion_service(poll(active=False))
        votes.findByPollUserAndSuggestion.return_value = None
        with pytest.raises(ValueError, match="closed"):
            service.castVote(1, 7, 1, "Yes")
        votes.save.assert_not_called()

    def test_UnvotedMembersIncludesMembersWhoHaveNotCastAnyVote(self):
        service, _, _, _, _, _, _ = suggestion_service(poll([Vote(1, 7, 2, 1, "no")]))
        assert [user.userId for user in service.getUnvotedMembers(4, 1)] == [1, 3]

    def test_StatusRequiresAnActivePoll(self):
        service, _, _, _, _, _, _ = suggestion_service()
        with pytest.raises(LookupError, match="no active poll"):
            service.getPollStatus(4, 1)

    def test_ResetDeletesThePollAndClearsGeneratorState(self):
        existing = poll([Vote(1, 7, 1, 1, "yes")])
        service, generator, polls, _, _, _, _ = suggestion_service(existing)
        service.resetActivePoll(4, 1)
        polls.delete.assert_called_once_with(existing)
        generator.resetMeetingSuggestions.assert_called_once_with()

    def test_ResetByAnOutsiderLeavesPollAndVotesUntouched(self):
        service, generator, polls, groups, _, _, _ = suggestion_service(poll())
        groups.isMember.return_value = False
        with pytest.raises(PermissionError, match="group members"):
            service.resetActivePoll(4, 99)
        polls.delete.assert_not_called()
        generator.resetMeetingSuggestions.assert_not_called()

    def test_FinalizeUsesHighestTallyClosesPollAndNotifiesAllMembers(self):
        current = poll([Vote(1, 7, 1, 2, "yes"), Vote(2, 7, 2, 1, "maybe")])
        service, _, polls, _, _, meetings, mail = suggestion_service(current)
        result = service.confirmFinalTime(4, None, 1, "Project meeting")
        assert result.meetingId == 12
        assert result.scheduledSlots[0].startTime == slot(17).startTime
        assert meetings.save.call_args.args[0].scheduledSlots[0].startTime == slot(17).startTime
        assert polls.save.call_args.args[0].isActive is False
        mail.dispatchManualReminder.assert_called_once()
        assert mail.dispatchManualReminder.call_args.args[:2] == (4, [1, 2, 3])

    def test_FinalizeWithoutPositiveVotesDoesNotSaveOrNotify(self):
        service, _, polls, _, _, meetings, mail = suggestion_service(poll([Vote(1, 7, 1, 1, "no")]))
        with pytest.raises(ValueError, match="No suggestion has a yes or maybe vote"):
            service.confirmFinalTime(4, None, 1)
        meetings.save.assert_not_called()
        polls.save.assert_not_called()
        mail.dispatchManualReminder.assert_not_called()


class TestSchedulingController:
    """3.1.19–3.1.22 Request validation and status responses."""

    def test_IncompleteChoiceListSavesNoVotes(self):
        service, auth = Mock(), Mock()
        auth.requireSession.return_value.userId = 1
        result = SchedulingController(service, auth).handleCastVote({
            "token": "tok", "pollId": 7,
            "choices": [{"suggestionId": 1, "preference": "Yes"}, {"suggestionId": 2}],
        })
        assert result.status == Response.INVALID
        service.castVote.assert_not_called()

    def test_PollStatusReturnsOnlyPublicFieldsForPendingVoters(self):
        service, auth = Mock(), Mock()
        auth.requireSession.return_value.userId = 1
        service.getPollStatus.return_value = poll([Vote(1, 7, 1, 1, "yes")])
        service.getUnvotedMembers.return_value = [member(2)]
        result = SchedulingController(service, auth).handleGetPollStatus({"token": "tok", "groupId": 4})
        assert result.status == Response.OK
        assert result.data["voteTally"] == {1: 1.0, 2: 0.0}
        assert result.data["unvotedMembers"][0]["email"] == "user2@ilstu.edu"
        assert "passwordHash" not in result.data["unvotedMembers"][0]


class TestPollRepositories:
    """3.1.19 and 3.1.21 Vote persistence and complete poll deletion."""

    def test_VoteRepositoryUpsertsThePreferenceForOneSuggestion(self):
        db = Mock(spec=Database)
        VoteRepository(db).save(Vote(9, 7, 2, 1, "maybe"))
        sql, params = db.sql.call_args.args
        assert "ON CONFLICT (pollId, userId, suggestionId)" in sql
        assert params == [7, 2, 1, "maybe"]

    def test_DeletingPollDeletesVotesBeforeSuggestionsAndPoll(self):
        db = Mock(spec=Database)
        MeetingPollRepository(db).delete(poll())
        statements = [item.args[0] for item in db.sql.call_args_list]
        assert statements == [
            "DELETE FROM votes WHERE pollId = ?",
            "DELETE FROM pollSuggestions WHERE pollId = ?",
            "DELETE FROM meetingPolls WHERE pollId = ?",
        ]
        assert all(item.args[1] == [7] for item in db.sql.call_args_list)


class TestMeetingRetrievalService:
    """3.1.23–3.1.24 Active meeting lookup and export authorization."""

    def test_ListsOnlyScheduledMeetingsFromTheUsersRepositoryQuery(self):
        repo = Mock()
        scheduled = ScheduledMeeting(12, 4, "Active", [slot()])
        cancelled = ScheduledMeeting(13, 4, "Old", [slot()], ScheduledMeeting.CANCELLED)
        repo.findAllByUserId.return_value = [scheduled, cancelled]
        service = MeetingRetrievalService(repo, None, IcsExporter())
        assert service.getUserMeetings(2) == [scheduled]
        repo.findAllByUserId.assert_called_once_with(2)

    def test_CancelledOrOtherUsersMeetingCannotBeExported(self):
        repo, exporter = Mock(), Mock()
        repo.findAllByUserId.return_value = [ScheduledMeeting(13, 4, "Old", [slot()], ScheduledMeeting.CANCELLED)]
        service = MeetingRetrievalService(repo, None, exporter)
        with pytest.raises(LookupError, match="Meeting not found"):
            service.exportMeetingToIcs(2, 13)
        exporter.exportMeetingToIcs.assert_not_called()


class TestMeetingController:
    """3.1.23–3.1.24 Token-scoped meeting access."""

    def test_ExportPassesAuthenticatedUserIdAndReturnsCalendarBytes(self):
        retrieval, auth = Mock(), Mock()
        auth.requireSession.return_value.userId = 2
        retrieval.exportMeetingToIcs.return_value = b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
        result = MeetingController(retrieval, auth).handleExportIcs({"token": "tok", "meetingId": 12})
        assert result.status == Response.OK
        assert result.data["fileName"] == "meeting-12.ics"
        assert result.data["content"].startswith(b"BEGIN:VCALENDAR")
        retrieval.exportMeetingToIcs.assert_called_once_with(2, 12)


class TestIcsExporter:
    """3.1.24 Standard calendar structure and recurring meeting rule."""

    def test_WeeklyMeetingExportsOneEventWithARecurrenceRule(self):
        weekly = TimeSlot(datetime(2026, 11, 2, 15), datetime(2026, 11, 2, 16), "weekly")
        data = IcsExporter().exportMeetingToIcs(ScheduledMeeting(12, 4, "Project", [weekly]))
        assert data.count(b"BEGIN:VEVENT") == 1
        assert b"DTSTART:20261102T150000Z\r\n" in data
        assert b"DTEND:20261102T160000Z\r\n" in data
        assert b"RRULE:FREQ=WEEKLY\r\n" in data
        assert data.endswith(b"END:VCALENDAR\r\n")


class TestGroupService:
    """3.1.25–3.1.26 Conflict reports and group reminders."""

    def test_ConflictNoticeGoesToOtherOptedInMembersOnly(self):
        groups, email, retrieval, templates = Mock(), Mock(), Mock(), Mock()
        groups.findMembers.return_value = [member(1), member(2), member(3, reminders=False)]
        retrieval.getMeetingForUser.return_value = ScheduledMeeting(12, 4, "Project", [slot()])
        templates.buildConflictNoticeEmail.return_value = "conflict body"
        service = GroupService(groups, Mock(), emailService=email, retrievalService=retrieval,
                               conflictTemplateFactory=templates)
        service.dispatchManualConflictReport(1, 12, "Exam")
        retrieval.getMeetingForUser.assert_called_once_with(1, 12)
        email.sendBulkEmail.assert_called_once_with(
            ["user2@ilstu.edu"], "Schedule conflict reported", "conflict body"
        )

    def test_NonMemberCannotSendReminders(self):
        groups, email = Mock(), Mock()
        groups.findById.return_value = Group(4, "Project", "")
        groups.isMember.return_value = False
        service = GroupService(groups, Mock(), emailService=email, reminderTemplateFactory=Mock())
        with pytest.raises(PermissionError, match="group members"):
            service.dispatchManualReminder(4, [2], "Please vote", senderUserId=99)
        email.sendBulkEmail.assert_not_called()

    def test_ReminderFiltersNonMembersAndOptedOutMembers(self):
        groups, email, templates = Mock(), Mock(), Mock()
        groups.findById.return_value = Group(4, "Project", "")
        groups.isMember.return_value = True
        groups.findMembers.return_value = [member(1), member(2), member(3, reminders=False)]
        templates.buildReminderEmail.return_value = "reminder body"
        service = GroupService(groups, Mock(), emailService=email, reminderTemplateFactory=templates)
        service.dispatchManualReminder(4, [2, 3, 99], "Please vote", senderUserId=1)
        email.sendBulkEmail.assert_called_once_with(
            ["user2@ilstu.edu"], "Reminder from Project", "reminder body"
        )


class TestGroupController:
    """3.1.25–3.1.26 Authenticated conflict and reminder requests."""

    def test_MalformedReminderTargetListDoesNotCallService(self):
        service, auth = Mock(), Mock()
        auth.requireSession.return_value.userId = 1
        result = GroupController(service, auth).handleSendManualReminder({
            "token": "tok", "groupId": 4, "targetUserIds": "2,3", "message": "Please vote",
        })
        assert result.status == Response.INVALID
        service.dispatchManualReminder.assert_not_called()

    def test_ConflictRequestUsesTheAuthenticatedReporter(self):
        service, auth = Mock(), Mock()
        auth.requireSession.return_value.userId = 1
        result = GroupController(service, auth).handleReportConflict({
            "token": "tok", "meetingId": 12, "reason": "Exam",
        })
        assert result.status == Response.OK
        service.dispatchManualConflictReport.assert_called_once_with(1, 12, "Exam")


class TestSchedulingMenu:
    """3.1.19–3.1.20 Voting choices and pending-voter reminder option."""

    def test_PollMenuDisplaysActiveGroupBanner(self):
        io, scheduling, groups = Mock(), Mock(), Mock()
        session_state = SessionState()
        session_state.set_token("tok")
        session_state.set_active_group_id(4, "Project")
        io.prompt_choice.return_value = 6
        scheduling.handleGetActivePollDetails.return_value = Response(
            Response.OK, data={"poll": None, "summary": "This group has no active poll."}
        )
        menu = SchedulingMenu(io, session_state, scheduling, Mock(), groups, Mock())

        menu._handle_poll_flow()

        assert call(
            "=== Meeting Polls & Suggestions Menu ===\nActive Group: Project (ID: 4)"
        ) in io.print_output.call_args_list

    def test_VoteSendsEachDisplayedPreferenceWithItsSuggestionId(self):
        io, scheduling = Mock(), Mock()
        io.prompt_choice.side_effect = [1, 3]
        scheduling.handleCastVote.return_value = Response(Response.OK)
        menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())
        menu._vote("tok", {
            "pollId": 7,
            "suggestions": [
                {"suggestionId": 1, "startTime": slot(15).startTime, "endTime": slot(15).endTime, "cadence": "once"},
                {"suggestionId": 2, "startTime": slot(17).startTime, "endTime": slot(17).endTime, "cadence": "once"},
            ],
        })
        assert scheduling.handleCastVote.call_args_list == [
            call({"token": "tok", "pollId": 7, "choices": [{"suggestionId": 1, "preference": "Yes"}]}),
            call({"token": "tok", "pollId": 7, "choices": [{"suggestionId": 2, "preference": "Can't make it"}]}),
        ]

    def test_StatusReminderTargetsOnlyMembersStillWaitingToVote(self):
        io, scheduling, groups, membership = Mock(), Mock(), Mock(), Mock()
        io.prompt_choice.return_value = 1
        io.prompt_string.return_value = ""
        scheduling.fetchActivePoll.return_value = poll()
        scheduling.fetchPollStatus.return_value = {"unvotedMembers": [{"email": "user2@ilstu.edu"}]}
        scheduling.handleGetPollStatus.return_value = Response(Response.OK, data={})
        groups.handleSendManualReminder.return_value = Response(Response.OK)
        membership.fetchGroupMembers.return_value = [member(1), member(2), member(3)]
        menu = SchedulingMenu(io, Mock(), scheduling, Mock(), groups, membership)
        menu._show_poll_status("tok", 4, {"pollId": 7})
        request = groups.handleSendManualReminder.call_args.args[0]
        assert request["targetUserIds"] == [2]
        assert request["groupId"] == 4
        assert "Poll 7" in request["message"]
