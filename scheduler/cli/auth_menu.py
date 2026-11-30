from __future__ import annotations

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.auth_controller import AuthController
from scheduler.controllers.user_controller import UserController
from scheduler.controllers.password_recovery_controller import PasswordRecoveryController
from scheduler.controllers.membership_controller import MembershipController


class AuthMenu(BaseMenu):
    def __init__(
        self,
        io: ConsoleIO,
        session_state: SessionState,
        auth_controller: AuthController,
        user_controller: UserController,
        recovery_controller: PasswordRecoveryController,
        membership_controller: MembershipController,
    ) -> None:
        super().__init__(io, session_state)
        self.auth_controller = auth_controller
        self.user_controller = user_controller
        self.recovery_controller = recovery_controller
        self.membership_controller = membership_controller

    def show_guest_menu(self) -> None:
        while not self.session_state.is_authenticated():
            self.io.print_output("=== Welcome to the Scheduler ===")
            choice = self.io.prompt_choice(
                [
                    "Log In",
                    "Create Account",
                    "Forgot / Reset Password",
                    "Redeem Group Invite Token",
                    "Exit Application",
                ]
            )
            if choice == 1:
                self._handle_login_flow()
            elif choice == 2:
                self._handle_register_flow()
            elif choice == 3:
                self._handle_recovery_flow()
            elif choice == 4:
                self._handle_invite_token_flow()
            elif choice == 5:
                self.io.print_output("=== Thank you for using the Scheduler - Have a great day! ===")
                raise SystemExit(0)

    def _handle_login_flow(self) -> None:
        email = self.io.prompt_string("Email")
        password = self.io.prompt_password("Password")
        try:
            token = self.auth_controller.handle_login(email, password)
            self.session_state.set_token(token)
            self.io.print_output("Login successful!")
        except Exception as e:
            self.io.print_output(f"Login failed: {e}")

    def _handle_register_flow(self) -> None:
        email = self.io.prompt_string("Email")
        password = self.io.prompt_password("Password")
        first_name = self.io.prompt_string("First Name")
        last_name = self.io.prompt_string("Last Name")
        result = self.user_controller.handle_register_user(email, password, first_name, last_name)
        self.io.print_output(result)

    def _handle_recovery_flow(self) -> None:
        choice = self.io.prompt_choice(["Request Reset Link", "Complete Reset with Token", "Back"])
        if choice == 1:
            email = self.io.prompt_string("Registered Email")
            self.io.print_output(self.recovery_controller.handle_forgot_password(email))
        elif choice == 2:
            reset_token = self.io.prompt_string("Reset Token")
            new_password = self.io.prompt_password("New Password")
            self.io.print_output(self.recovery_controller.handle_reset_password(reset_token, new_password))

    def _handle_invite_token_flow(self) -> None:
        self.io.print_output("Please log in or register an account before redeeming an invite token.")
        has_account = self.io.prompt_choice(["I have an account (Log in)", "Create a new account first", "Cancel"])
        if has_account == 2:
            self._handle_register_flow()
        if has_account in (1, 2):
            self._handle_login_flow()
            if self.session_state.is_authenticated():
                invite_token = self.io.prompt_string("Enter Invitation Token (or press Enter to cancel)")
                if not invite_token:
                    self.io.print_output("Invitation redemption cancelled.")
                    return
                action = self.io.prompt_choice(["Accept Invitation", "Decline Invitation", "Cancel"])
                if action == 3:
                    self.io.print_output("Invitation redemption cancelled.")
                    return
                token = self.session_state.get_token()
                if action == 1:
                    self.io.print_output(self.membership_controller.handle_accept_invite(token, invite_token))
                else:
                    self.io.print_output(self.membership_controller.handle_decline_invite(token, invite_token))
