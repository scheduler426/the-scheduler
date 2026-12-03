from __future__ import annotations

from scheduler.cli.auth_menu import AuthMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.group_menu import GroupMenu
from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.results import show_result, SessionExpiredError
from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.cli.session_state import SessionState
from scheduler.controllers.auth_controller import AuthController


class CLIApp:
    def __init__(
        self,
        io: ConsoleIO,
        session_state: SessionState,
        auth_menu: AuthMenu,
        profile_menu: ProfileMenu,
        group_menu: GroupMenu,
        scheduling_menu: SchedulingMenu,
        auth_controller: AuthController,
    ) -> None:
        self.io = io
        self.session_state = session_state
        self.auth_menu = auth_menu
        self.profile_menu = profile_menu
        self.group_menu = group_menu
        self.scheduling_menu = scheduling_menu
        self.auth_controller = auth_controller

    def run(self) -> None:
        while True:
            if not self.session_state.is_authenticated():
                self.auth_menu.show_guest_menu()
            else:
                try:
                    self._show_main_menu()
                except SessionExpiredError:
                    self.session_state.clear()

    def _show_main_menu(self) -> None:
        self.io.print_output("=== Main Menu ===")
        choice = self.io.prompt_choice(
            [
                "Profile & Availability",
                "Group Management",
                "Scheduling & Meetings",
                "Redeem Group Invite Token",
                "Log Out",
            ]
        )
        if choice == 1:
            self.profile_menu.show()
        elif choice == 2:
            self.group_menu.show()
        elif choice == 3:
            self.scheduling_menu.show()
        elif choice == 4:
            self.auth_menu.handle_authenticated_invite_flow()
        elif choice == 5:
            token = self.session_state.get_token()
            logout_response = self.auth_controller.handleLogout({"token": token})
            if logout_response.status == "unauthenticated":
                self.io.print_output("Your session has expired. Please log in again.")
            else:
                show_result(self.io, logout_response, "Logged out.")
            self.session_state.clear()
