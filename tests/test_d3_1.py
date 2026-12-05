# Tests for D3-1: import an .ics calendar

from datetime import datetime

import pytest

from scheduler.application import buildApplication
from scheduler.domain.meeting_generator import MeetingGenerator
from scheduler.infrastructure.duckdb_connection import DuckDBConnection
from scheduler.infrastructure.ics_parser import IcsParser
from scheduler.repositories.availability_schedule_repository import AvailabilityScheduleRepository
from scheduler.infrastructure.auth_email_template_factory import AuthEmailTemplateFactory
from scheduler.infrastructure.email_service import EmailService
from scheduler.infrastructure.password_hasher import PasswordHasher
from scheduler.repositories.user_repository import UserRepository
from scheduler.services.user_service import UserService

ICS = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
       b"DTSTART:20261103T150000Z\r\nDTEND:20261103T160000Z\r\n"
       b"END:VEVENT\r\nEND:VCALENDAR\r\n")


def makeService():
    db = DuckDBConnection(":memory:")
    app = buildApplication(db, secretKey="test-secret", mailHost="console")
    app.userController.handleRegisterUser(
        {"email": "ada@ilstu.edu", "password": "secret12", "firstName": "Ada", "lastName": "Lovelace"}
    )
    token = app.authController.handleLogin({"email": "ada@ilstu.edu", "password": "secret12"}).data["token"]
    userId = app.sessionManager.getSession(token).userId
    return UserService(
        UserRepository(db),
        PasswordHasher(),
        EmailService(host="console"),
        AuthEmailTemplateFactory(),
        scheduleRepo=AvailabilityScheduleRepository(db),
        parser=IcsParser(),
    ), userId


def test_parse_one_event():
    slots = IcsParser().parseToSlots(ICS)
    assert len(slots) == 1
    assert slots[0].startTime.hour == 15
    assert slots[0].endTime.hour == 16
    assert slots[0].cadence == "once"


def test_bad_file_keeps_old_slots():
    service, userId = makeService()
    service.importIcsCalendar(userId, "cal.ics", ICS)
    with pytest.raises(ValueError):
        service.importIcsCalendar(userId, "cal.ics", b"hello")
    slots = service.getUserAvailability(userId).retrieveAvailabilitySchedule()
    assert len(slots) == 1

def test_all_day_event_is_skipped_not_fatal():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART;VALUE=DATE:20261103\r\n"
        b"DTEND;VALUE=DATE:20261104\r\n"
        b"END:VEVENT\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"DTEND:20261103T160000Z\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    slots = IcsParser().parseToSlots(ics)
    assert len(slots) == 1
    assert slots[0].startTime.hour == 15

def test_folded_line_and_missing_dtend():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"DTEND:20261103T16\r\n"
        b" 0000Z\r\n"
        b"END:VEVENT\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261104T150000Z\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    slots = IcsParser().parseToSlots(ics)
    assert len(slots) == 1
    assert slots[0].endTime.hour == 16


def test_imported_event_is_treated_as_blocked_time():
    # The imported 15:00-16:00 event must be excluded from meeting suggestions.
    service, userId = makeService()
    service.importIcsCalendar(userId, "cal.ics", ICS)
    schedule = service.getUserAvailability(userId)

    generator = MeetingGenerator()
    generator.setMeetingConstraints(
        windowStart=datetime(2026, 11, 3, 9, 0),
        windowEnd=datetime(2026, 11, 3, 17, 0),
        durationMinutes=60,
        stepMinutes=60,
        cadence="once",
    )
    suggestions = generator.generateMeetingSuggestions([schedule])

    assert suggestions
    assert all(
        not (slot.startTime < datetime(2026, 11, 3, 16, 0) and slot.endTime > datetime(2026, 11, 3, 15, 0))
        for slot in suggestions
    )


def test_duration_sets_the_end_when_dtend_is_missing():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART;TZID=America/Chicago:20260817T140000\r\n"
        b"DURATION:PT1H15M\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    slots = IcsParser().parseToSlots(ics)
    assert len(slots) == 1
    assert slots[0].startTime.hour == 14
    assert slots[0].startTime.minute == 0
    assert slots[0].endTime.hour == 15
    assert slots[0].endTime.minute == 15


@pytest.mark.parametrize(
    ("start", "duration", "byDays", "expectedFirst", "expectedLast", "expectedCount"),
    [
        (
            "20260817T140000",
            "PT1H15M",
            "TU,TH",
            datetime(2026, 8, 18, 14, 0),
            datetime(2026, 12, 3, 14, 0),
            32,
        ),
        (
            "20260809T160000",
            "PT1H50M",
            "MO,WE,FR",
            datetime(2026, 8, 10, 16, 0),
            datetime(2026, 12, 4, 16, 0),
            51,
        ),
    ],
)
def test_weekly_rrule_expands_to_individual_class_occurrences(
    start, duration, byDays, expectedFirst, expectedLast, expectedCount
):
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        f"DTSTART:{start}\r\n"
        f"DURATION:{duration}\r\n"
        f"RRULE:FREQ=WEEKLY;BYDAY={byDays};UNTIL=20261205\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()

    slots = IcsParser().parseToSlots(ics)

    assert len(slots) == expectedCount
    assert slots[0].startTime == expectedFirst
    assert slots[-1].startTime == expectedLast
    assert slots[-1].endTime.date() == expectedLast.date()
    assert all(slot.cadence == "once" for slot in slots)
    assert len({slot.groupId for slot in slots}) == 1
    assert {slot.groupCadence for slot in slots} == {"weekly"}
    repeatedSlots = IcsParser().parseToSlots(ics)
    assert {slot.groupId for slot in repeatedSlots} == {slots[0].groupId}


def test_event_missing_end_and_duration_warns_instead_of_silently_dropping():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"SUMMARY:No end time\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"END:VEVENT\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261104T150000Z\r\n"
        b"DTEND:20261104T160000Z\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    parser = IcsParser()
    slots = parser.parseToSlots(ics)
    assert len(slots) == 1
    assert slots[0].startTime.day == 4
    assert len(parser.importWarnings) == 1
    assert "No end time" in parser.importWarnings[0]


def test_unsupported_recurrence_without_duration_also_warns():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"RRULE:FREQ=MONTHLY\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    parser = IcsParser()
    with pytest.raises(ValueError):
        parser.parseToSlots(ics)
    assert len(parser.importWarnings) == 1


def test_event_fully_missing_end_time_raises_when_it_is_the_only_event():
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    with pytest.raises(ValueError):
        IcsParser().parseToSlots(ics)


def test_import_surfaces_warning_through_the_service():
    service, userId = makeService()
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000Z\r\n"
        b"END:VEVENT\r\n"
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261104T150000Z\r\n"
        b"DTEND:20261104T160000Z\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    warnings = service.importIcsCalendar(userId, "cal.ics", ics)
    assert len(warnings) == 1
    assert "no end time" in warnings[0]
    slots = service.getAvailabilitySchedule(userId).retrieveAvailabilitySchedule()
    assert len(slots) == 1


def test_import_weekly_rrule_persists_each_occurrence():
    service, userId = makeService()
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        "DTSTART;TZID=America/Chicago:20260817T140000\r\n"
        "DURATION:PT1H15M\r\n"
        "RRULE:FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20261205\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()

    service.importIcsCalendar(userId, "classes.ics", ics)

    slots = service.getAvailabilitySchedule(userId).retrieveAvailabilitySchedule()
    assert len(slots) == 32
    assert slots[0].startTime == datetime(2026, 8, 18, 14, 0)
    assert slots[-1].endTime == datetime(2026, 12, 3, 15, 15)
    assert all(slot.cadence == "once" for slot in slots)
    assert len({slot.groupId for slot in slots}) == 1
    assert {slot.groupCadence for slot in slots} == {"weekly"}

    service.importIcsCalendar(userId, "classes.ics", ics)
    reimportedSlots = service.getAvailabilitySchedule(userId).retrieveAvailabilitySchedule()
    assert len(reimportedSlots) == len(slots)
    assert {slot.groupId for slot in reimportedSlots} == {slots[0].groupId}


def test_identical_uidless_events_have_stable_distinct_group_ids():
    event = (
        b"BEGIN:VEVENT\r\n"
        b"DTSTART:20261103T150000\r\n"
        b"DTEND:20261103T160000\r\n"
        b"SUMMARY:Same event\r\n"
        b"END:VEVENT\r\n"
    )
    ics = b"BEGIN:VCALENDAR\r\n" + event + event + b"END:VCALENDAR\r\n"

    slots = IcsParser().parseToSlots(ics)
    groupIds = [slot.groupId for slot in slots]

    assert len(set(groupIds)) == 2
    assert [slot.groupId for slot in IcsParser().parseToSlots(ics)] == groupIds

    service, userId = makeService()
    service.importIcsCalendar(userId, "duplicate-events.ics", ics)
    service.importIcsCalendar(userId, "duplicate-events.ics", ics)
    savedSlots = service.getAvailabilitySchedule(userId).retrieveAvailabilitySchedule()
    assert len(savedSlots) == 2
    assert {slot.groupId for slot in savedSlots} == set(groupIds)