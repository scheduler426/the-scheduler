# Tests for D3-2: view and edit my availability

from datetime import date, datetime
from unittest.mock import Mock

import pytest

from scheduler.application import buildApplication
from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.domain.time_slot import TimeSlot
from scheduler.infrastructure.duckdb_connection import DuckDBConnection

WEEKLY = {"startTime": datetime(2026, 11, 2, 15, 0), "endTime": datetime(2026, 11, 2, 16, 0), "cadence": "weekly"}
ICS = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
       b"DTSTART:20261103T150000Z\r\nDTEND:20261103T160000Z\r\n"
       b"END:VEVENT\r\nEND:VCALENDAR\r\n")


def makeApp():
    app = buildApplication(DuckDBConnection(":memory:"), secretKey="test-secret", mailHost="console")
    app.userController.handleRegisterUser(
        {"email": "ada@ilstu.edu", "password": "secret12", "firstName": "Ada", "lastName": "Lovelace"}
    )
    token = app.authController.handleLogin({"email": "ada@ilstu.edu", "password": "secret12"}).data["token"]
    return app.userController, token


def test_update_then_get():
    ctrl, token = makeApp()
    assert ctrl.handleUpdateSchedule({"token": token, "slots": [WEEKLY]}).status == "ok"
    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 1
    assert slots[0]["cadence"] == "weekly"


def test_group_metadata_survives_schedule_save_and_reload():
    ctrl, token = makeApp()
    identifiedSlot = {
        "startTime": datetime(2027, 1, 5, 12),
        "endTime": datetime(2027, 1, 5, 13),
        "cadence": "once",
        "groupId": "series-a",
        "groupCadence": "weekly",
    }

    assert ctrl.handleUpdateSchedule({"token": token, "slots": [identifiedSlot]}).status == "ok"

    assert ctrl.handleGetSchedule({"token": token}).data["slots"] == [identifiedSlot]


@pytest.mark.parametrize(
    ("groupId", "groupCadence"),
    [("series-a", None), (None, "weekly")],
)
def test_time_slot_rejects_partial_group_metadata(groupId, groupCadence):
    with pytest.raises(ValueError):
        TimeSlot(
            datetime(2027, 1, 5, 12),
            datetime(2027, 1, 5, 13),
            "once",
            groupId,
            groupCadence,
        )


@pytest.mark.parametrize("groupCadence", ["once", "daily", "weekly"])
def test_time_slot_accepts_supported_group_cadences(groupCadence):
    slot = TimeSlot(
        datetime(2027, 1, 5, 12),
        datetime(2027, 1, 5, 13),
        "once",
        "series-a",
        groupCadence,
    )

    assert slot.groupCadence == groupCadence


def test_time_slot_accepts_repeat_until_keyword():
    slot = TimeSlot(
        datetime(2027, 1, 5, 12),
        datetime(2027, 1, 5, 13),
        "weekly",
        repeatUntil=date(2027, 2, 2),
    )

    assert slot.repeatUntil == date(2027, 2, 2)


@pytest.mark.parametrize(
    ("metadata", "error"),
    [
        ({"groupId": "series-a"}, "group identifier requires a group cadence"),
        ({"groupCadence": "weekly"}, "group cadence requires a group identifier"),
        (
            {"groupId": "series-a", "groupCadence": "monthly"},
            "Unsupported group cadence",
        ),
        ({"groupId": " ", "groupCadence": "once"}, "non-empty string"),
    ],
)
def test_controller_rejects_partial_group_metadata(metadata, error):
    ctrl, token = makeApp()
    slot = {
        "startTime": datetime(2027, 1, 5, 12),
        "endTime": datetime(2027, 1, 5, 13),
        "cadence": "once",
        **metadata,
    }

    response = ctrl.handleUpdateSchedule({"token": token, "slots": [slot]})

    assert response.status == "invalid"
    assert error in response.message


def test_imported_weekly_series_keep_distinct_groups_and_reimport_is_idempotent():
    ctrl, token = makeApp()
    ics = (
        b"BEGIN:VCALENDAR\r\n"
        b"BEGIN:VEVENT\r\nUID:mw-series\r\n"
        b"DTSTART:20270118T120000\r\n"
        b"DTEND:20270118T130000\r\n"
        b"RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270421\r\n"
        b"END:VEVENT\r\n"
        b"BEGIN:VEVENT\r\nUID:tuesday-series\r\n"
        b"DTSTART:20270105T120000\r\n"
        b"DTEND:20270105T130000\r\n"
        b"RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20270130\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )

    assert ctrl.handleUploadIcs(
        {"token": token, "fileName": "classes.ics", "fileBytes": ics}
    ).status == "ok"
    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 32
    assert {slot["groupId"] for slot in slots} == {
        "ics:uid:mw-series",
        "ics:uid:tuesday-series",
    }
    assert {slot["groupCadence"] for slot in slots} == {"weekly"}

    menu = ProfileMenu(Mock(), SessionState(), ctrl, None)
    assert menu._format_schedule_slots(slots) == [
        "Cadence: weekly | First held: 2027-01-05 | Last held: 2027-01-26 | "
        "Days: Tu | Time: 12:00 PM - 01:00 PM",
        "Cadence: weekly | First held: 2027-01-18 | Last held: 2027-04-21 | "
        "Days: M/W | Time: 12:00 PM - 01:00 PM",
    ]

    assert ctrl.handleUploadIcs(
        {"token": token, "fileName": "classes.ics", "fileBytes": ics}
    ).status == "ok"
    assert len(ctrl.handleGetSchedule({"token": token}).data["slots"]) == len(slots)


def test_empty_list_clears():
    ctrl, token = makeApp()
    ctrl.handleUpdateSchedule({"token": token, "slots": [WEEKLY]})
    assert ctrl.handleUpdateSchedule({"token": token, "slots": []}).status == "ok"
    assert ctrl.handleGetSchedule({"token": token}).data == {"slots": []}


def test_upload_valid_ics():
    ctrl, token = makeApp()
    assert ctrl.handleUploadIcs({"token": token, "fileName": "cal.ics", "fileBytes": ICS}).status == "ok"
    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert [s["cadence"] for s in slots] == ["once"]


def test_upload_text_is_invalid_and_keeps_old_slots():
    ctrl, token = makeApp()
    ctrl.handleUploadIcs({"token": token, "fileName": "cal.ics", "fileBytes": ICS})
    assert ctrl.handleUploadIcs({"token": token, "fileName": "a.txt", "fileBytes": b"hello"}).status == "invalid"
    assert len(ctrl.handleGetSchedule({"token": token}).data["slots"]) == 1


def test_upload_ics_with_skipped_event_reports_warning():
    ctrl, token = makeApp()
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
    response = ctrl.handleUploadIcs({"token": token, "fileName": "cal.ics", "fileBytes": ics})
    assert response.status == "ok"
    assert "no end time" in response.data
    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 1


def test_no_token_is_unauthenticated():
    ctrl, token = makeApp()
    assert ctrl.handleGetSchedule({}).status == "unauthenticated"
    assert ctrl.handleUpdateSchedule({"slots": []}).status == "unauthenticated"
    assert ctrl.handleUploadIcs({"fileName": "cal.ics", "fileBytes": ICS}).status == "unauthenticated"
    assert ctrl.handleAddScheduleSlots({"slots": []}).status == "unauthenticated"


def test_add_schedule_slots_appends_to_existing_schedule():
    ctrl, token = makeApp()
    ctrl.handleUpdateSchedule({"token": token, "slots": [WEEKLY]})
    second = {"startTime": datetime(2026, 11, 5, 9, 0), "endTime": datetime(2026, 11, 5, 10, 0), "cadence": "once"}

    assert ctrl.handleAddScheduleSlots({"token": token, "slots": [second]}).status == "ok"

    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 2
    assert {slot["cadence"] for slot in slots} == {"weekly", "once"}


def test_add_schedule_slots_skips_exact_duplicate():
    ctrl, token = makeApp()
    ctrl.handleUpdateSchedule({"token": token, "slots": [WEEKLY]})

    assert ctrl.handleAddScheduleSlots({"token": token, "slots": [WEEKLY]}).status == "ok"

    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 1


def test_add_schedule_slots_to_empty_schedule():
    ctrl, token = makeApp()

    assert ctrl.handleAddScheduleSlots({"token": token, "slots": [WEEKLY]}).status == "ok"

    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 1
    assert slots[0]["cadence"] == "weekly"


def test_importing_ics_merges_with_the_existing_schedule_instead_of_replacing_it():
    ctrl, token = makeApp()
    assert ctrl.handleUpdateSchedule({"token": token, "slots": [WEEKLY]}).status == "ok"

    assert ctrl.handleUploadIcs({"token": token, "fileName": "cal.ics", "fileBytes": ICS}).status == "ok"

    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 2
    assert {slot["cadence"] for slot in slots} == {"weekly", "once"}


def test_a_second_ics_import_merges_with_the_first_import():
    ctrl, token = makeApp()
    ctrl.handleUploadIcs({"token": token, "fileName": "cal.ics", "fileBytes": ICS})
    secondIcs = (
        b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
        b"DTSTART:20261110T150000Z\r\nDTEND:20261110T160000Z\r\n"
        b"END:VEVENT\r\nEND:VCALENDAR\r\n"
    )

    assert ctrl.handleUploadIcs({"token": token, "fileName": "cal2.ics", "fileBytes": secondIcs}).status == "ok"

    slots = ctrl.handleGetSchedule({"token": token}).data["slots"]
    assert len(slots) == 2