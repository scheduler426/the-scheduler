from datetime import date, datetime, time, timedelta
from unittest.mock import Mock

from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response
from scheduler.domain import field_rules
from scheduler.domain.time_slot import TimeSlot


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
def test_edit_schedule_uses_view_format_and_numbers_slots_for_removal():
    io = Mock()
    io.prompt_choice.side_effect = [2, 4]
    io.prompt_optional_int.return_value = 1
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = [
        TimeSlot(datetime(2026, 12, 3, 14), datetime(2026, 12, 3, 15, 15))
    ]
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    summary = (
        "Cadence: once | First held: 2026-12-03 | Last held: 2026-12-03 | "
        "Days: Th | Time: 02:00 PM - 03:15 PM"
    )
    assert f"Current Slots:\n  {summary}" in printed
    assert f"  [1] {summary}" in printed
    assert any("Choose Save Changes to apply." in message for message in printed)
    user_controller.handleUpdateSchedule.assert_not_called()


def test_remove_schedule_lists_seven_groups_for_more_than_two_hundred_occurrences():
    io = Mock()
    io.prompt_choice.side_effect = [2, 4]
    io.prompt_optional_int.return_value = 1
    user_controller = Mock()
    patterns = [(0, 8), (1, 9), (2, 10), (3, 11), (4, 12), (0, 14), (1, 15)]
    first_monday = datetime(2026, 1, 5)
    user_controller.fetchScheduleSlots.return_value = [
        TimeSlot(
            (first_monday + timedelta(weeks=week, days=weekday)).replace(hour=hour),
            (first_monday + timedelta(weeks=week, days=weekday)).replace(hour=hour + 1),
        )
        for week in range(30)
        for weekday, hour in patterns
    ]
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    removal_options = [message for message in printed if message.startswith("  [")]
    current_displays = [
        message for message in printed if message.startswith("Current Slots:\n")
    ]
    assert len(user_controller.fetchScheduleSlots.return_value) == 210
    assert len(removal_options) == 7
    assert [message.split("]", 1)[0] for message in removal_options] == [
        f"  [{index}" for index in range(1, 8)
    ]
    assert [len(message.splitlines()) - 1 for message in current_displays] == [7, 6]
    assert any("Marked 30 saved occurrences for removal:" in message for message in printed)
    user_controller.handleUpdateSchedule.assert_not_called()


def test_removed_slots_are_persisted_only_when_save_changes_is_selected():
    io = Mock()
    io.prompt_choice.side_effect = [2, 3]
    io.prompt_optional_int.return_value = 1
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = [
        TimeSlot(datetime(2026, 12, 3, 14), datetime(2026, 12, 3, 15, 15))
    ]
    user_controller.handleUpdateSchedule.return_value = Response(Response.OK, data={})
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    user_controller.handleUpdateSchedule.assert_called_once_with(
        {"token": "test-token", "slots": []}
    )


def test_adding_weekly_blocked_slot_matches_view_availability_format():
    io = Mock()
    io.prompt_choice.side_effect = [1, 1, 4]
    io.prompt_until_valid.side_effect = [
        date(2027, 1, 12),
        date(2027, 4, 29),
        [1, 3],
        time(9, 35),
        time(10, 50),
    ]
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    assert (
        "Current Slots:\n  Cadence: weekly | First held: 2027-01-12 | "
        "Last held: 2027-04-29 | Days: Tu/Th | Time: 09:35 AM - 10:50 AM"
    ) in printed
    user_controller.handleUpdateSchedule.assert_not_called()


def test_adding_once_blocked_slot_matches_view_availability_format():
    io = Mock()
    io.prompt_choice.side_effect = [1, 2, 4]
    io.prompt_until_valid.side_effect = [
        date(2027, 2, 1),
        time(14, 0),
        time(15, 15),
    ]
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    assert (
        "Current Slots:\n  Cadence: once | First held: 2027-02-01 | "
        "Last held: 2027-02-01 | Days: M | Time: 02:00 PM - 03:15 PM"
    ) in printed
    user_controller.handleUpdateSchedule.assert_not_called()


def test_weekly_blocked_slot_with_no_matching_days_is_not_added():
    io = Mock()
    io.prompt_choice.side_effect = [1, 1, 4]
    io.prompt_until_valid.side_effect = [
        date(2027, 1, 12),
        date(2027, 1, 12),
        [3],
        time(9, 0),
        time(10, 0),
    ]
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    assert any(
        "No matching dates between First Held and Last Held for the selected days." in message
        for message in printed
    )
    assert "Current Slots: (None)" in printed
    user_controller.handleUpdateSchedule.assert_not_called()


def test_cancelling_cadence_choice_does_not_add_a_slot():
    io = Mock()
    io.prompt_choice.side_effect = [1, 3, 4]
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    assert "Add time slot cancelled." in printed
    io.prompt_until_valid.assert_not_called()
    assert "Current Slots: (None)" in printed


def test_cancelling_mid_weekly_entry_does_not_add_a_slot():
    io = Mock()
    io.prompt_choice.side_effect = [1, 1, 4]
    io.prompt_until_valid.side_effect = [date(2027, 1, 12), None]
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, SessionState(), user_controller, Mock())

    menu._handle_manual_edit_schedule("test-token")

    printed = [call.args[0] for call in io.print_output.call_args_list]
    assert "Add time slot cancelled." in printed
    assert "Current Slots: (None)" in printed
    user_controller.handleUpdateSchedule.assert_not_called()
