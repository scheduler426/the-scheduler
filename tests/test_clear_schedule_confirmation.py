"""Test that clearing the availability schedule requires confirmation."""

from unittest.mock import Mock

from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response


def _make_menu(confirm_choice: int):
    io = Mock()
    io.prompt_choice.return_value = confirm_choice
    session_state = SessionState()
    session_state.set_token("token")
    user_controller = Mock()
    user_controller.handleUpdateSchedule.return_value = Response(Response.OK, data={})
    menu = ProfileMenu(io, session_state, user_controller, Mock())
    return menu, io, user_controller


def test_clearSchedulePromptsWarningAndConfirmation() -> None:
    menu, io, user_controller = _make_menu(confirm_choice=1)

    menu._handle_clear_schedule_flow("token")

    warning_calls = [
        call for call in io.print_output.call_args_list if "WARNING" in call.args[0]
    ]
    assert warning_calls, "Expected a warning to be printed before clearing"
    io.prompt_choice.assert_called_once()


def test_confirmingClearScheduleClearsSchedule() -> None:
    menu, io, user_controller = _make_menu(confirm_choice=1)

    menu._handle_clear_schedule_flow("token")

    user_controller.handleUpdateSchedule.assert_called_once_with(
        {"token": "token", "slots": []}
    )


def test_cancellingClearScheduleLeavesScheduleUnchanged() -> None:
    menu, io, user_controller = _make_menu(confirm_choice=2)

    menu._handle_clear_schedule_flow("token")

    user_controller.handleUpdateSchedule.assert_not_called()
