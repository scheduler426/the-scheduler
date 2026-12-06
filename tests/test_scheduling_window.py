"""Date-range and daily-hour boundaries for meeting suggestion generation."""

from datetime import date, datetime, time
from unittest.mock import Mock

import pytest

from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.application import buildApplication
from scheduler.controllers.scheduling_controller import SchedulingController
from scheduler.controllers.response import Response
from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.meeting_generator import MeetingGenerator
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.group import Group
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.time_slot import TimeSlot
from scheduler.infrastructure.duckdb_connection import DuckDBConnection
from scheduler.infrastructure.ics_exporter import IcsExporter
from scheduler.repositories.meeting_poll_repository import MeetingPollRepository
from scheduler.repositories.group_repository import GroupRepository
from scheduler.repositories.scheduled_meeting_repository import ScheduledMeetingRepository


def generator(start=date(2026, 12, 7), end=date(2026, 12, 9), **other):
    result = MeetingGenerator()
    constraints = {
        "searchStartDate": start, "searchEndDate": end,
        "dailyStartTime": time(9), "dailyEndTime": time(22),
        "durationMinutes": 60, "cadence": "once",
    }
    constraints.update(other)
    result.setMeetingConstraints(**constraints)
    return result


def test_suggestions_are_spread_across_inclusive_dates_without_overnight_times():
    suggestions = generator().generateMeetingSuggestions([AvailabilitySchedule(1, [])])
    assert [slot.startTime.date() for slot in suggestions[:3]] == [
        date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9),
    ]
    assert len(suggestions) == 5
    assert all(time(9) <= slot.startTime.time() and slot.endTime.time() <= time(22) for slot in suggestions)
    assert all(slot.startTime.date() == slot.endTime.date() for slot in suggestions)


def test_exact_daily_start_and_end_are_allowed_but_busy_slots_are_excluded():
    first = AvailabilitySchedule(1, [TimeSlot(datetime(2026, 12, 7, 10), datetime(2026, 12, 7, 11))])
    second = AvailabilitySchedule(2, [])
    suggestions = generator(end=date(2026, 12, 7), maxSuggestions=30).generateMeetingSuggestions([first, second])
    assert suggestions[0].startTime == datetime(2026, 12, 7, 9)
    assert any(slot.endTime == datetime(2026, 12, 7, 22) for slot in suggestions)
    assert all(not slot.overlaps(first.retrieveAvailabilitySchedule()[0]) for slot in suggestions)


def test_meeting_longer_than_daily_hours_is_rejected():
    with pytest.raises(ValueError, match="fit within the daily hours"):
        generator(end=date(2026, 12, 7), durationMinutes=781)


@pytest.mark.parametrize("start, end, daily_start, daily_end", [
    (date(2026, 12, 9), date(2026, 12, 7), time(9), time(22)),
    (date(2026, 12, 7), date(2026, 12, 7), time(22), time(9)),
    (date(2026, 12, 7), date(2026, 12, 7), time(9), time(9)),
])
def test_reversed_or_empty_search_windows_are_rejected(start, end, daily_start, daily_end):
    with pytest.raises(ValueError):
        generator(start=start, end=end, dailyStartTime=daily_start, dailyEndTime=daily_end)


def test_weekly_repeat_checks_conflicts_only_through_the_search_end_date():
    busy_next_week = AvailabilitySchedule(1, [
        TimeSlot(datetime(2026, 12, 14, 9), datetime(2026, 12, 14, 10))
    ])
    one_week = generator(
        start=date(2026, 12, 7), end=date(2026, 12, 7),
        dailyEndTime=time(10), cadence="weekly",
    ).generateMeetingSuggestions([busy_next_week])
    assert len(one_week) == 1
    assert one_week[0].repeatUntil == date(2026, 12, 7)

    three_weeks = generator(
        start=date(2026, 12, 7), end=date(2026, 12, 21),
        dailyEndTime=time(10), cadence="weekly", maxSuggestions=10,
    ).generateMeetingSuggestions([busy_next_week])
    assert all(slot.startTime.date() != date(2026, 12, 7) for slot in three_weeks)


def test_daily_meeting_occurs_each_day_in_the_search_range_only():
    suggestions = generator(
        start=date(2026, 12, 7), end=date(2026, 12, 9),
        dailyEndTime=time(10), cadence="daily",
    ).generateMeetingSuggestions([AvailabilitySchedule(1, [])])
    assert len(suggestions) == 1
    meeting = suggestions[0]
    assert meeting.startTime == datetime(2026, 12, 7, 9)
    assert meeting.repeatUntil == date(2026, 12, 9)
    assert all(meeting.occursAt(datetime(2026, 12, day, 9)) for day in (7, 8, 9))
    assert not meeting.occursAt(datetime(2026, 12, 10, 9))


def test_weekly_candidates_start_in_first_week_and_stop_at_search_end():
    suggestions = generator(
        start=date(2026, 12, 7), end=date(2026, 12, 21),
        dailyEndTime=time(10), cadence="weekly", maxSuggestions=10,
    ).generateMeetingSuggestions([AvailabilitySchedule(1, [])])
    assert suggestions
    assert all(slot.startTime.date() <= date(2026, 12, 13) for slot in suggestions)
    monday = next(slot for slot in suggestions if slot.startTime.date() == date(2026, 12, 7))
    assert all(monday.occursAt(datetime(2026, 12, day, 9)) for day in (7, 14, 21))
    assert not monday.occursAt(datetime(2026, 12, 28, 9))


def test_repeat_end_survives_poll_and_meeting_save_reload_and_old_rows_migrate(tmp_path):
    path = str(tmp_path / "schedule.duckdb")
    old = DuckDBConnection(path)
    old_slot = TimeSlot(datetime(2026, 12, 7, 9), datetime(2026, 12, 7, 10), "weekly")
    poll_id = MeetingPollRepository(old).save(MeetingPoll(None, 4, datetime(2026, 12, 6), True, {1: old_slot}))
    meeting_id = ScheduledMeetingRepository(old).save(ScheduledMeeting(None, 4, "Old", [old_slot]))
    old.sql("INSERT INTO groupRoster VALUES (4, 1)")
    old.sql("ALTER TABLE pollSuggestions DROP COLUMN repeatUntil")
    old.sql("ALTER TABLE meetingSlots DROP COLUMN repeatUntil")
    old.close()

    migrated = DuckDBConnection(path)
    assert MeetingPollRepository(migrated).findById(poll_id).suggestions[1].repeatUntil is None
    assert ScheduledMeetingRepository(migrated).findAllByUserId(1)[0].scheduledSlots[0].repeatUntil is None
    bounded = TimeSlot(datetime(2026, 12, 7, 11), datetime(2026, 12, 7, 12), "weekly", date(2027, 1, 4))
    bounded_poll = MeetingPollRepository(migrated).save(MeetingPoll(None, 4, datetime(2026, 12, 6), True, {1: bounded}))
    bounded_meeting = ScheduledMeetingRepository(migrated).save(ScheduledMeeting(None, 4, "New", [bounded]))
    migrated.close()

    reloaded = DuckDBConnection(path)
    assert MeetingPollRepository(reloaded).findById(bounded_poll).suggestions[1].repeatUntil == date(2027, 1, 4)
    assert next(m for m in ScheduledMeetingRepository(reloaded).findAllByUserId(1) if m.meetingId == bounded_meeting).scheduledSlots[0].repeatUntil == date(2027, 1, 4)
    reloaded.close()


def test_bounded_repeat_is_exported_with_an_until_date():
    bounded = TimeSlot(datetime(2026, 12, 7, 9), datetime(2026, 12, 7, 10), "weekly", date(2027, 1, 4))
    content = IcsExporter().exportMeetingToIcs(ScheduledMeeting(1, 4, "Weekly", [bounded]))
    assert b"RRULE:FREQ=WEEKLY;UNTIL=20270104T235959Z\r\n" in content


def test_cli_prompts_for_dates_and_daily_hours_without_another_end_date():
    io, scheduling = Mock(), Mock()
    io.prompt_until_valid.side_effect = [date(2026, 12, 7), date(2026, 12, 9), None, None]
    io.prompt_optional_int.return_value = 60
    io.prompt_choice.return_value = 3
    scheduling.handleGenerateSuggestions.return_value = Response(Response.OK)
    menu = SchedulingMenu(io, Mock(), scheduling, Mock(), Mock(), Mock())
    menu._generate_suggestions("tok", 4)
    request = scheduling.handleGenerateSuggestions.call_args.args[0]
    assert request == {
        "token": "tok", "groupId": 4,
        "searchStartDate": date(2026, 12, 7), "searchEndDate": date(2026, 12, 9),
        "dailyStartTime": time(9), "dailyEndTime": time(22),
        "durationMinutes": 60, "cadence": "weekly",
    }
    assert io.prompt_until_valid.call_count == 4


def test_date_range_requests_default_to_one_time_and_9_to_22():
    auth, service = Mock(), Mock()
    auth.requireSession.return_value.userId = 1
    service.generateSuggestions.return_value = MeetingPoll(
        1, 4, datetime(2026, 12, 8), True, {1: TimeSlot(datetime(2026, 12, 7, 9), datetime(2026, 12, 7, 10))}
    )
    result = SchedulingController(service, auth).handleGenerateSuggestions({
        "token": "tok", "groupId": 4,
        "searchStartDate": date(2026, 12, 7), "searchEndDate": date(2026, 12, 8),
    })
    assert result.status == "ok"
    constraints = service.generateSuggestions.call_args.args[1]
    assert (constraints["dailyStartTime"], constraints["dailyEndTime"], constraints["cadence"]) == (
        time(9), time(22), "once"
    )


def test_two_members_generate_vote_finalize_and_export_in_the_daily_window():
    app = buildApplication(DuckDBConnection(":memory:"), secretKey="test-secret", mailHost="console")
    try:
        people = []
        for number, blocked_hour in ((1, 9), (2, 10)):
            email = f"member{number}@ilstu.edu"
            assert app.userController.handleRegisterUser({
                "email": email, "password": "secret12", "firstName": "Test", "lastName": f"Member{number}",
            }).status == "ok"
            token = app.authController.handleLogin({"email": email, "password": "secret12"}).data["token"]
            user_id = app.sessionManager.getSession(token).userId
            assert app.userController.handleUpdateSchedule({
                "token": token, "slots": [{
                    "startTime": datetime(2026, 12, 7, blocked_hour),
                    "endTime": datetime(2026, 12, 7, blocked_hour + 1), "cadence": "once",
                }],
            }).status == "ok"
            people.append((token, user_id))
        groups = GroupRepository(app.database)
        group_id = groups.save(Group(None, "Project", ""))
        for _, user_id in people:
            groups.addMember(group_id, user_id)

        result = app.schedulingController.handleGenerateSuggestions({
            "token": people[0][0], "groupId": group_id,
            "searchStartDate": date(2026, 12, 7), "searchEndDate": date(2026, 12, 8),
            "dailyStartTime": time(9), "dailyEndTime": time(12),
            "durationMinutes": 60, "cadence": "once",
        })
        assert result.status == "ok", result.message
        suggestions = result.data["suggestions"]
        assert [item["startTime"] for item in suggestions[:2]] == [
            datetime(2026, 12, 7, 11), datetime(2026, 12, 8, 9),
        ]
        for token, _ in people:
            assert app.schedulingController.handleCastVote({
                "token": token, "pollId": result.data["pollId"],
                "choices": [{"suggestionId": suggestions[0]["suggestionId"], "preference": "Yes"}],
            }).status == "ok"
        finalized = app.schedulingController.handleFinalizeMeeting({
            "token": people[0][0], "groupId": group_id,
            "suggestionId": suggestions[0]["suggestionId"],
        })
        assert finalized.status == "ok", finalized.message
        exported = app.meetingController.handleExportIcs({
            "token": people[1][0], "meetingId": finalized.data["meetingId"],
        })
        assert exported.status == "ok"
        assert b"DTSTART:20261207T110000Z" in exported.data["content"]
    finally:
        app.close()
