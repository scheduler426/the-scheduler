"""Test that the manual schedule editor presents slots as blocked time, not available time."""

from unittest.mock import Mock

from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState


def _make_menu():
    io = Mock()
    io.prompt_choice.return_value = 4  # "Cancel Without Saving"
    session_state = SessionState()
    session_state.set_token("token")
    user_controller = Mock()
    user_controller.fetchScheduleSlots.return_value = []
    menu = ProfileMenu(io, session_state, user_controller, Mock())
    return menu, io, user_controller


def test_editScheduleOffersAddBlockedTimeSlotNotAvailable() -> None:
    menu, io, user_controller = _make_menu()

    menu._handle_manual_edit_schedule("token")

    options = io.prompt_choice.call_args[0][0]
    assert "Add Blocked Time Slot" in options
    assert "Add Available Time Slot" not in options
