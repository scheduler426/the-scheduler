"""Regression coverage for voter display and meeting calendar export paths."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.controllers.response import Response
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.domain.vote import Vote


def slot(hour=15):
    return TimeSlot(datetime(2026, 11, 2, hour), datetime(2026, 11, 2, hour + 1))


def poll(votes=None):
    return MeetingPoll(
        7, 4, datetime.now() + timedelta(days=1), True,
        {1: slot(15), 2: slot(17)}, votes,
    )


def member(user_id):
    return User(user_id, f"user{user_id}@ilstu.edu", "hash", "Test", f"User{user_id}", True)


def test_one_member_appears_once_after_voting_on_every_suggestion():
    votes = [
        Vote(1, 7, 1, 1, "yes"), Vote(2, 7, 1, 2, "maybe"),
        Vote(3, 7, 2, 1, "no"), Vote(4, 7, 2, 2, "yes"),
    ]
    current = poll(votes)
    assert current.alreadyVoted == [1, 2]
    assert current.voteTally == {1: 1.0, 2: 1.5}


def test_status_shows_each_voter_once_without_printing_raw_poll_again():
    io, scheduling, membership = Mock(), Mock(), Mock()
    scheduling.fetchActivePoll.return_value = poll()
    scheduling.fetchPollStatus.return_value = {
        "alreadyVoted": [1, 1, 2, 2], "unvotedMembers": [],
    }
    scheduling.formatPollDetails.return_value = "Poll 7 status"
    membership.fetchGroupMembers.return_value = [member(1), member(2)]
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), membership)

    menu._show_poll_status("tok", 4, {"pollId": 7})

    output = io.print_output.call_args.args[0]
    assert "\n\nVoted: user1@ilstu.edu, user2@ilstu.edu\nNot voted: none" in output
    scheduling.handleGetPollStatus.assert_not_called()


@pytest.mark.parametrize("folder_input", [True, False])
def test_export_accepts_folder_or_full_ics_file_path(tmp_path, folder_input):
    io, meeting_controller = Mock(), Mock()
    io.prompt_optional_int.return_value = 12
    destination = tmp_path if folder_input else tmp_path / "chosen.ics"
    expected = tmp_path / "meeting-12.ics" if folder_input else destination
    io.prompt_string.return_value = str(destination)
    meeting_controller.fetchUserMeetings.return_value = [ScheduledMeeting(12, 4, "Project", [slot()])]
    meeting_controller.handleGetMyMeetings.return_value = Response(Response.OK, data=[])
    content = b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
    meeting_controller.handleExportIcs.return_value = Response(
        Response.OK, data={"fileName": "meeting-12.ics", "content": content}
    )
    menu = SchedulingMenu(io, Mock(), Mock(), meeting_controller, Mock(), Mock())

    menu._export_meeting("tok")

    assert expected.read_bytes() == content
    io.print_output.assert_any_call(f"Saved calendar to {expected}.")
