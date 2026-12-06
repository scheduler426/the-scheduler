from datetime import date, datetime, timedelta
from unittest.mock import Mock

from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.controllers.response import Response
from scheduler.controllers.scheduling_controller import SchedulingController
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.domain.vote import Vote
from scheduler.slot_formatting import format_slot_details


def recurring_slot(day, hour=11, repeat_until=date(2027, 4, 30)):
    start = datetime(day.year, day.month, day.day, hour, 0, 7)
    return TimeSlot(start, start + timedelta(hours=1, microseconds=123), "weekly", repeat_until)


def test_recurring_suggestion_display_uses_actual_occurrences_and_times():
    poll = MeetingPoll(
        1, 3, datetime(2026, 12, 8, 11, 39, 45, 836130), True,
        {1: recurring_slot(date(2027, 1, 11))},
    )

    text = SchedulingController(Mock(), Mock()).formatPollDetails(poll)

    assert "Closes: 2026-12-08 11:39" in text
    assert "  suggestionId: 1\n  weekday: Monday" in text
    assert "  startTime: 11:00\n  endTime: 12:00" in text
    assert "2027-01-11 11:00" not in text
    assert "  First occurrence: 2027-01-11" in text
    assert "  Last occurrence: 2027-04-26" in text
    assert "repeatUntil" not in text


def test_nonrecurring_suggestion_uses_date_instead_of_occurrence_fields():
    slot = TimeSlot(
        datetime(2026, 10, 3, 9), datetime(2026, 10, 3, 10), "once"
    )
    poll = MeetingPoll(7, 4, datetime(2026, 10, 1), True, {4: slot})
    controller = SchedulingController(Mock(), Mock())

    detailed = controller.formatPollDetails(poll)
    compact = controller.formatPollDetails(poll, compactSuggestions=True)
    top = controller.formatTopSuggestions(poll)

    assert format_slot_details(slot) == [
        "  weekday: Saturday",
        "  startTime: 09:00",
        "  endTime: 10:00",
        "  cadence: once",
        "  Date: 2026-10-03",
    ]
    assert "  First occurrence:" not in detailed
    assert "  Last occurrence:" not in detailed
    expected = "suggestionId: 4; Saturday, 09:00 to 10:00; once; Date: 2026-10-03"
    assert expected in compact
    assert expected in top
    assert "From 2026-10-03 to 2026-10-03" not in compact + top


def test_active_poll_summary_uses_compact_suggestion_rows():
    suggestion = TimeSlot(
        datetime(2026, 10, 3, 9), datetime(2026, 10, 3, 10),
        "weekly", repeatUntil=date(2026, 10, 17),
    )
    active_poll = MeetingPoll(7, 4, datetime(2026, 10, 1), True, {4: suggestion})
    service, auth = Mock(), Mock()
    auth.requireSession.return_value.userId = 1
    service.findActivePoll.return_value = active_poll

    response = SchedulingController(service, auth).handleGetActivePollDetails({
        "token": "token",
        "groupId": 4,
    })

    assert response.status == Response.OK
    assert (
        "suggestionId: 4; Saturdays, 09:00 to 10:00; weekly; "
        "From 2026-10-03 to 2026-10-17; tally: 0.0"
    ) in response.data["summary"]


def test_top_three_suggestions_are_ranked_stably_and_keep_finalization_details():
    slots = {
        3: TimeSlot(
            datetime(2027, 1, 16, 10), datetime(2027, 1, 16, 11),
            "weekly", repeatUntil=date(2027, 1, 30),
        ),
        2: TimeSlot(
            datetime(2027, 1, 12, 10), datetime(2027, 1, 12, 11),
            "weekly", repeatUntil=date(2027, 1, 26),
        ),
        1: TimeSlot(
            datetime(2027, 1, 13, 10), datetime(2027, 1, 13, 11),
            "weekly", repeatUntil=date(2027, 1, 27),
        ),
        4: TimeSlot(
            datetime(2027, 1, 14, 10), datetime(2027, 1, 14, 11),
            "weekly", repeatUntil=date(2027, 1, 28),
        ),
    }
    votes = [
        Vote(1, 7, 1, 3, "yes"), Vote(2, 7, 2, 3, "yes"),
        Vote(3, 7, 1, 2, "yes"), Vote(4, 7, 2, 2, "yes"),
        Vote(5, 7, 1, 1, "yes"),
    ]
    poll = MeetingPoll(7, 4, datetime(2027, 1, 1), True, slots, votes)
    controller = SchedulingController(Mock(), Mock())
    scheduling = Mock()
    scheduling.fetchActivePoll.return_value = poll
    scheduling.fetchPollStatus.return_value = {"unvotedMembers": []}
    scheduling.formatTopSuggestions.side_effect = controller.formatTopSuggestions
    scheduling.formatPollDetails.side_effect = controller.formatPollDetails
    io = Mock()
    io.prompt_optional_int.return_value = None
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())

    menu._finalize("token", 4, {"pollId": 7})

    output = io.print_output.call_args_list[0].args[0]
    all_options, top = output.split("\n\nTop 3 suggestions:", 1)
    top = f"Top 3 suggestions:{top}"
    top_ids = [
        int(line.split(": ", 1)[1].split(";", 1)[0])
        for line in top.splitlines()
        if line.startswith("  suggestionId:")
    ]
    assert top_ids == [3, 2, 1]
    top_lines = top.splitlines()
    assert top_lines[0] == "Top 3 suggestions:"
    assert top_lines[1] == (
        "  suggestionId: 3; Saturdays, 10:00 to 11:00 ; weekly; "
        "From 2027-01-16 to 2027-01-30; tally: 2.0"
    )
    assert top_lines[2].startswith("  suggestionId: 2; Tuesdays, 10:00 to 11:00")
    assert top_lines[3].startswith("  suggestionId: 1; Wednesdays, 10:00 to 11:00")
    assert output.endswith("\n")
    assert all_options.startswith("Poll 7 for group 4")
    assert "Suggestions:" in all_options
    assert "  suggestionId: 4" in all_options
    assert "; tally: 1.0" in all_options
    scheduling.handleFinalizeMeeting.assert_not_called()


def test_compact_poll_suggestions_align_columns():
    poll = MeetingPoll(
        7, 4, datetime(2027, 1, 1), True,
        {
            4: TimeSlot(
                datetime(2027, 1, 16, 9), datetime(2027, 1, 16, 10),
                "weekly", repeatUntil=date(2027, 1, 30),
            ),
            12: TimeSlot(
                datetime(2027, 1, 12, 10), datetime(2027, 1, 12, 11),
                "daily", repeatUntil=date(2027, 1, 14),
            ),
        },
    )

    text = SchedulingController(Mock(), Mock()).formatPollDetails(
        poll, compactSuggestions=True
    )
    rows = [line for line in text.splitlines() if line.startswith("  suggestionId:")]

    assert rows[0].startswith("  suggestionId:  4;")
    assert rows[1].startswith("  suggestionId: 12;")
    assert len({row.index(";") for row in rows}) == 1
    assert len({row.index("tally:") for row in rows}) == 1
    assert "Saturdays, 09:00 to 10:00" in rows[0]
    assert "Daily, 10:00 to 11:00" in rows[1]
    assert "; daily " in rows[1]


def test_regular_poll_suggestion_options_have_blank_lines_between_entries():
    poll = MeetingPoll(
        7, 4, datetime(2027, 1, 1), True,
        {
            1: TimeSlot(datetime(2027, 1, 11, 10), datetime(2027, 1, 11, 11)),
            2: TimeSlot(datetime(2027, 1, 12, 10), datetime(2027, 1, 12, 11)),
        },
    )

    text = SchedulingController(Mock(), Mock()).formatPollDetails(poll)

    assert "tally: 0.0\n\n  suggestionId: 2" in text


def test_top_suggestions_handles_fewer_than_three():
    poll = MeetingPoll(
        1, 3, datetime(2027, 1, 1), True,
        {8: TimeSlot(datetime(2027, 1, 11, 9), datetime(2027, 1, 11, 10))},
    )

    text = SchedulingController(Mock(), Mock()).formatTopSuggestions(poll)

    assert text.count("suggestionId:") == 1
    assert "suggestionId: 8" in text


def test_vote_status_has_one_blank_before_sections_and_no_blank_between():
    scheduling, membership = Mock(), Mock()
    active_poll = Mock(pollId=7)
    scheduling.fetchActivePoll.return_value = active_poll
    scheduling.fetchPollStatus.return_value = {
        "alreadyVoted": [1], "unvotedMembers": [{"email": "second@example.com"}],
    }
    scheduling.formatPollDetails.return_value = "Poll details"
    membership.fetchGroupMembers.return_value = [
        User(1, "first@example.com", "hash", "First", "Member", True),
        User(2, "second@example.com", "hash", "Second", "Member", True),
    ]
    io = Mock()
    io.prompt_choice.return_value = 2
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), membership)

    menu._show_poll_status("token", 3, {"pollId": 7})

    output = io.print_output.call_args.args[0]
    assert output == (
        "Poll details\n\nVoted: first@example.com\n"
        "Not voted: second@example.com"
    )
    scheduling.formatPollDetails.assert_called_once_with(
        active_poll, compactSuggestions=True
    )


def test_vote_status_empty_sections_render_as_none():
    scheduling, membership = Mock(), Mock()
    scheduling.fetchActivePoll.return_value = Mock(pollId=7)
    scheduling.fetchPollStatus.return_value = {"alreadyVoted": [], "unvotedMembers": []}
    scheduling.formatPollDetails.return_value = "Poll details"
    membership.fetchGroupMembers.return_value = []
    menu = SchedulingMenu(Mock(), Mock(), scheduling, Mock(), Mock(), membership)

    menu._show_poll_status("token", 3, {"pollId": 7})

    assert menu.io.print_output.call_args.args[0] == (
        "Poll details\n\nVoted: none\nNot voted: none"
    )


def test_scheduled_meeting_display_includes_group_name_but_not_meeting_name():
    meeting_controller, group_controller, io = Mock(), Mock(), Mock()
    start = datetime(2027, 1, 12, 12, 30)
    meeting_controller.handleGetMyMeetings.return_value = Response(
        Response.OK,
        data=[{
            "meetingId": 12,
            "groupId": 3,
            "meetingName": "Do not display",
            "status": "scheduled",
            "scheduledSlots": [{
                "startTime": start,
                "endTime": start + timedelta(hours=1),
                "cadence": "weekly",
                "repeatUntil": date(2027, 4, 30),
            }],
        }],
    )
    group_controller.fetchUserGroups.return_value = [Mock(groupId=3, groupName="Project Team")]
    menu = SchedulingMenu(io, Mock(), Mock(), meeting_controller, group_controller, Mock())

    assert menu._show_my_meetings("token")

    output = io.print_output.call_args.args[0]
    assert "groupId: 3\ngroupName: Project Team" in output
    assert "meetingName" not in output
    assert "Scheduled Slots:" in output
    assert "weekday: Tuesday" in output
    assert "startTime: 12:30\n  endTime: 13:30" in output
    assert "Last occurrence: 2027-04-27" in output
    assert "scheduledSlots:" not in output
    assert "status: scheduled" in output


def test_generated_suggestions_use_readable_slot_details():
    io, scheduling = Mock(), Mock()
    io.prompt_until_valid.side_effect = [
        date(2027, 1, 12), date(2027, 4, 30), None, None,
    ]
    io.prompt_optional_int.return_value = 60
    io.prompt_choice.return_value = 3
    start = datetime(2027, 1, 12, 12, 30)
    scheduling.handleGenerateSuggestions.return_value = Response(
        Response.OK,
        data={
            "pollId": 1,
            "groupId": 3,
            "closesAt": datetime(2026, 12, 8, 11, 39, 45, 836130),
            "isActive": True,
            "suggestions": [
                {
                    "suggestionId": 1,
                    "startTime": start,
                    "endTime": start + timedelta(hours=1),
                    "cadence": "weekly",
                    "repeatUntil": date(2027, 4, 30),
                },
                {
                    "suggestionId": 2,
                    "startTime": start + timedelta(days=1),
                    "endTime": start + timedelta(days=1, hours=1),
                    "cadence": "weekly",
                    "repeatUntil": date(2027, 4, 30),
                },
            ],
        },
    )
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())

    menu._generate_suggestions("token", 3)

    output = io.print_output.call_args.args[0]
    assert "Closes: 2026-12-08 11:39" in output
    assert "suggestionId: 1\n  weekday: Tuesday" in output
    assert "startTime: 12:30\n  endTime: 13:30" in output
    assert "Last occurrence: 2027-04-27" in output
    assert "Last occurrence: 2027-04-27\n\n  suggestionId: 2" in output
    assert "2027-01-12 12:30:00" not in output


def test_vote_options_use_same_readable_slot_details():
    io, scheduling = Mock(), Mock()
    io.prompt_choice.return_value = 4
    start = datetime(2027, 1, 12, 12, 30)
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())

    menu._vote("token", {
        "pollId": 1,
        "suggestions": [{
            "suggestionId": 2,
            "startTime": start,
            "endTime": start + timedelta(hours=1),
            "cadence": "weekly",
            "repeatUntil": date(2027, 4, 30),
        }],
    })

    option = io.print_output.call_args_list[1].args[0]
    assert "Option 1 of 1:\n  suggestionId: 2\n  weekday: Tuesday" in option
    assert "  startTime: 12:30\n  endTime: 13:30" in option
    assert "  Last occurrence: 2027-04-27" in option
    scheduling.handleCastVote.assert_not_called()


def test_finalized_meeting_uses_scheduled_slots_heading_and_readable_details():
    io, scheduling = Mock(), Mock()
    active_poll = Mock(pollId=7)
    scheduling.fetchActivePoll.return_value = active_poll
    scheduling.fetchPollStatus.return_value = {"unvotedMembers": []}
    scheduling.formatTopSuggestions.return_value = "Top suggestions"
    scheduling.formatPollDetails.return_value = "Poll details"
    start = datetime(2027, 1, 12, 12, 30)
    scheduling.handleFinalizeMeeting.return_value = Response(
        Response.OK,
        data={
            "meetingId": 1,
            "groupId": 3,
            "meetingName": "Group meeting",
            "status": "scheduled",
            "scheduledSlots": [{
                "startTime": start,
                "endTime": start + timedelta(hours=1),
                "cadence": "weekly",
                "repeatUntil": date(2027, 4, 30),
            }],
        },
    )
    io.prompt_optional_int.return_value = 2
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())

    menu._finalize("token", 3, {"pollId": 7})

    output = io.print_output.call_args_list[-1].args[0]
    assert "Scheduled Slots:" in output
    assert "weekday: Tuesday" in output
    assert "startTime: 12:30\n  endTime: 13:30" in output
    assert "Last occurrence: 2027-04-27" in output
    assert "scheduledSlots:" not in output
    assert scheduling.formatPollDetails.call_args.kwargs == {
        "compactSuggestions": True,
    }


def test_scheduled_meeting_display_survives_group_name_lookup_failure():
    meeting_controller, group_controller, io = Mock(), Mock(), Mock()
    meeting_controller.handleGetMyMeetings.return_value = Response(
        Response.OK,
        data=[{
            "meetingId": 12, "groupId": 3, "meetingName": "Hidden",
            "status": "scheduled", "scheduledSlots": [],
        }],
    )
    group_controller.fetchUserGroups.side_effect = LookupError("Group data unavailable")
    menu = SchedulingMenu(io, Mock(), Mock(), meeting_controller, group_controller, Mock())

    assert menu._show_my_meetings("token")

    output = io.print_output.call_args.args[0]
    assert "groupName: unavailable" in output
    assert "Group data unavailable" in io.print_output.call_args_list[0].args[0]
