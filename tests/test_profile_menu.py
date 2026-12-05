from datetime import datetime

from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response
from scheduler.domain import field_rules


class RecordingIO:
    def __init__(self):
        self.messages = []
        self.string_inputs = []

    def print_output(self, message):
        self.messages.append(message)

    def prompt_string(self, label):
        return self.string_inputs.pop(0)


class ScheduleController:
    def handleGetSchedule(self, request):
        return Response(
            Response.OK,
            data={
                "slots": [
                    {
                        "startTime": datetime(2026, 12, 3, 14, 0),
                        "endTime": datetime(2026, 12, 3, 15, 15),
                        "cadence": "once",
                    },
                    {
                        "startTime": datetime(2026, 12, 4, 16, 0),
                        "endTime": datetime(2026, 12, 4, 17, 50),
                        "cadence": "once",
                    },
                ]
            },
        )


def test_availability_schedule_lists_each_date_and_time():
    io = RecordingIO()
    menu = ProfileMenu(io, SessionState(), ScheduleController(), None)

    menu._handle_view_schedule("test-token")

    assert io.messages == [
        "=== Availability Schedule ===\n"
        "Cadence: once | First held: 2026-12-03 | Last held: 2026-12-03 | "
        "Days: Th | Time: 02:00 PM - 03:15 PM\n"
        "Cadence: once | First held: 2026-12-04 | Last held: 2026-12-04 | "
        "Days: F | Time: 04:00 PM - 05:50 PM"
    ]


def test_availability_schedule_groups_weekly_class_days():
    io = RecordingIO()
    menu = ProfileMenu(io, SessionState(), ScheduleController(), None)
    dates = [
        datetime(2026, 12, 7, 9),
        datetime(2026, 12, 9, 9),
        datetime(2026, 12, 11, 9),
        datetime(2026, 12, 14, 9),
        datetime(2026, 12, 16, 9),
        datetime(2026, 12, 18, 9),
    ]
    slots = [
        {"startTime": start, "endTime": start.replace(hour=10), "cadence": "once"}
        for start in dates
    ]

    lines = menu._format_schedule_slots(slots)

    assert lines == [
        "Cadence: weekly | First held: 2026-12-07 | Last held: 2026-12-18 | "
        "Days: MWF | Time: 09:00 AM - 10:00 AM"
    ]


def test_availability_schedule_infers_daily_and_shows_unbounded_recurrence():
    io = RecordingIO()
    menu = ProfileMenu(io, SessionState(), ScheduleController(), None)
    daily_dates = [datetime(2026, 12, day, 9) for day in (1, 2, 3)]
    slots = [
        {"startTime": start, "endTime": start.replace(hour=10), "cadence": "once"}
        for start in daily_dates
    ]
    weekly_start = datetime(2026, 12, 7, 14)
    slots.append(
        {
            "startTime": weekly_start,
            "endTime": weekly_start.replace(hour=15),
            "cadence": "weekly",
        }
    )
    daily_start = datetime(2026, 12, 1, 16)
    slots.append(
        {
            "startTime": daily_start,
            "endTime": daily_start.replace(hour=17),
            "cadence": "daily",
        }
    )

    lines = menu._format_schedule_slots(slots)

    assert lines == [
        "Cadence: daily | First held: 2026-12-01 | Last held: 2026-12-03 | "
        "Days: Tu/W/Th | Time: 09:00 AM - 10:00 AM",
        "Cadence: daily | First held: 2026-12-01 | Last held: Ongoing | "
        "Days: Every day | Time: 04:00 PM - 05:00 PM",
        "Cadence: weekly | First held: 2026-12-07 | Last held: Ongoing | "
        "Days: M | Time: 02:00 PM - 03:00 PM",
    ]


class RejectingUserController:
    # Fails the test if the oversized file ever reaches the controller
    def handleUploadIcs(self, request):
        raise AssertionError("handleUploadIcs should not be called for an oversized file")


def test_ics_import_rejects_oversized_file_before_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(field_rules, "MAX_GROUP_FILE_BYTES", 10)
    ics_path = tmp_path / "big.ics"
    ics_path.write_bytes(b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")

    io = RecordingIO()
    io.string_inputs = [str(ics_path), ""]
    session_state = SessionState()
    session_state.set_token("test-token")
    menu = ProfileMenu(io, session_state, RejectingUserController(), None)

    menu._handle_ics_import_flow()

    assert "Files must be 20 MiB or smaller" in io.messages
    assert ".ics import cancelled." in io.messages
