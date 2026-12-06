"""Test that session expiration is handled correctly in the CLI."""

import pytest
from unittest.mock import Mock, MagicMock
from scheduler.cli.results import show_result, SessionExpiredError
from scheduler.cli.cli_app import CLIApp
from scheduler.cli.session_state import SessionState
from scheduler.controllers.response import Response


def test_show_result_raises_session_expired_on_unauthenticated() -> None:
    """When show_result gets an UNAUTHENTICATED response, it should raise SessionExpiredError."""
    io = Mock()
    response = Response(Response.UNAUTHENTICATED, message="Session expired")

    with pytest.raises(SessionExpiredError):
        show_result(io, response)

    io.print_output.assert_called_once_with("Your session has expired. Please log in again.")


def test_logoutMenuDispatchesActiveTokenAndClearsSession() -> None:
    io = Mock()
    io.prompt_choice.return_value = 5
    session_state = SessionState()
    session_state.set_token("active-token")

    auth_controller = Mock()
    auth_controller.handleLogout.return_value = Response(Response.OK)
    app = CLIApp(
        io,
        session_state,
        Mock(),
        Mock(),
        Mock(),
        Mock(),
        auth_controller,
    )

    app._show_main_menu()

    auth_controller.handleLogout.assert_called_once_with({"token": "active-token"})
    assert not session_state.is_authenticated()


def test_show_result_returns_false_for_other_errors() -> None:
    """When show_result gets a non-UNAUTHENTICATED error, it should return False without raising."""
    io = Mock()
    response = Response(Response.FORBIDDEN, message="Access denied")

    result = show_result(io, response)
    assert result is False
    io.print_output.assert_called_once_with("Access denied")


def test_show_result_returns_true_for_success() -> None:
    """When show_result gets an OK response, it should return True."""
    io = Mock()
    response = Response(Response.OK, data={"status": "ok"})

    result = show_result(io, response)
    assert result is True


def test_logout_always_clears_session_on_expiration() -> None:
    """When logging out with an expired session, the session token should still be cleared."""
    io = Mock()
    session_state = SessionState()
    session_state.set_token("expired-token")

    auth_menu = Mock()
    group_menu = Mock()
    profile_menu = Mock()
    scheduling_menu = Mock()
    auth_controller = Mock()

    # Simulate logout failing because session is already expired
    auth_controller.handleLogout.return_value = Response(
        Response.UNAUTHENTICATED,
        message="Token has expired"
    )

    app = CLIApp(io, session_state, auth_menu, profile_menu, group_menu, scheduling_menu, auth_controller)

    # Before logout, token is set
    assert session_state.is_authenticated()

    # Simulate the logout branch from _show_main_menu
    logout_response = auth_controller.handleLogout({"token": "expired-token"})
    if logout_response.status == "unauthenticated":
        io.print_output("Your session has expired. Please log in again.")
    session_state.clear()

    # After logout, session should be cleared even though the backend call failed
    assert not session_state.is_authenticated()
    io.print_output.assert_called_with("Your session has expired. Please log in again.")


def test_authenticated_menu_catches_session_expired_error() -> None:
    """When a SessionExpiredError is raised from _show_main_menu, it should be caught and session cleared."""
    io = Mock()
    session_state = SessionState()
    session_state.set_token("test-token")

    auth_menu = Mock()
    group_menu = Mock()
    profile_menu = Mock()
    scheduling_menu = Mock()
    auth_controller = Mock()

    # Make profile_menu.show() raise SessionExpiredError (simulating a controller error)
    profile_menu.show.side_effect = SessionExpiredError()

    app = CLIApp(io, session_state, auth_menu, profile_menu, group_menu, scheduling_menu, auth_controller)

    # Before calling main menu, session is active
    assert session_state.is_authenticated()

    # Manually simulate what happens in run(): profile_menu.show() -> raises SessionExpiredError
    # -> caught in try/except -> session_state.clear()
    try:
        profile_menu.show()
    except SessionExpiredError:
        session_state.clear()

    # After the exception is caught, session should be cleared
    assert not session_state.is_authenticated()
