from __future__ import annotations

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.results import show_result
from scheduler.cli.session_state import SessionState
from scheduler.domain.field_rules import normalizeIlstuEmail, requirePassword, requirePersonName
from scheduler.controllers.auth_controller import AuthController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.password_recovery_controller import PasswordRecoveryController
from scheduler.controllers.user_controller import UserController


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
        email = self.io.prompt_optional_email("Email", normalizeIlstuEmail)
        if email is None:
            self.io.print_output("Login cancelled.")
            return
        password = self.io.prompt_password("Password")
        result = self.auth_controller.handleLogin({"email": email, "password": password})
        if result.status != "ok" or not result.data:
            self.io.print_output(result.message or "Login failed.")
            return
        self.session_state.set_token(result.data["token"])
        self.io.print_output("Login successful!")

    def _handle_register_flow(self) -> None:
        email = self.io.prompt_optional_email("Email", self.user_controller.checkRegistrationEmail)
        if email is None:
            self.io.print_output("Account creation cancelled.")
            return
        password = self.io.prompt_until_valid("Password", requirePassword, secret=True)
        first_name = self.io.prompt_until_valid("First Name", lambda name: requirePersonName(name, "First name"))
        last_name = self.io.prompt_until_valid("Last Name", lambda name: requirePersonName(name, "Last name"))
        show_result(
            self.io,
            self.user_controller.handleRegisterUser(
                {"email": email, "password": password, "firstName": first_name, "lastName": last_name}
            ),
            "Account created.",
        )

    def _handle_recovery_flow(self) -> None:
        choice = self.io.prompt_choice(["Request Reset Link", "Complete Reset with Token", "Back"])
        if choice == 1:
            # An unknown address and a bad one look the same, so this prompt does not check the email.
            email = self.io.prompt_string("Registered Email (or press Enter to cancel)")
            if not email:
                self.io.print_output("Password reset cancelled.")
                return
            show_result(self.io, self.recovery_controller.handleForgotPassword({"email": email}))
        elif choice == 2:
            try:
                reset_token = self.io.prompt_until_valid("Reset Token", self._accept_reset_token)
            except LookupError as error:
                self.io.print_output(str(error))
                return
            new_password = self.io.prompt_until_valid("New Password", requirePassword, secret=True)
            show_result(
                self.io,
                self.recovery_controller.handleResetPassword({"token": reset_token, "newPassword": new_password}),
                "Password updated.",
            )

    def handle_authenticated_invite_flow(self) -> None:
        invite_token = self.io.prompt_string("Enter Group Invite Token (or press Enter to cancel)")
        if not invite_token:
            self.io.print_output("Invitation redemption cancelled.")
            return
        self.io.print_output("")
        choice = self.io.prompt_choice(
            ["Accept Group Invitation", "Decline Group Invitation", "Back"]
        )
        if choice == 3:
            return
        token = self.session_state.get_token()
        if choice == 1:
            show_result(
                self.io,
                self.membership_controller.handleAcceptInvite({"token": token, "inviteToken": invite_token}),
                "Invitation accepted.",
            )
        elif choice == 2:
            show_result(
                self.io,
                self.membership_controller.handleDeclineInvite({"token": token, "inviteToken": invite_token}),
                "Invitation declined.",
            )

    def _accept_reset_token(self, token: str) -> str:
        self.recovery_controller.checkResetToken(token)
        return token

    def _handle_invite_token_flow(self) -> None:
        self.io.print_output("Please log in or register an account before redeeming an invite token.")
        has_account = self.io.prompt_choice(["I have an account (Log in)", "Create a new account first", "Cancel"])
        if has_account == 2:
            self._handle_register_flow()
        if has_account in (1, 2):
            self.io.print_output("\n=== Sign In to Scheduler ===\n")
            self.io.print_output("Please sign in to your Scheduler account to redeem this invitation.\n")
            self._handle_login_flow()
            if self.session_state.is_authenticated():
                self.io.print_output("")
                invite_token = self.io.prompt_string("Enter Invitation Token (or press Enter to cancel)")
                if not invite_token:
                    self.io.print_output("Invitation redemption cancelled.")
                    return
                self.io.print_output("")
                action = self.io.prompt_choice(["Accept Invitation", "Decline Invitation", "Cancel"])
                if action == 3:
                    self.io.print_output("Invitation redemption cancelled.")
                    return
                token = self.session_state.get_token()
                if action == 1:
                    show_result(
                        self.io,
                        self.membership_controller.handleAcceptInvite({"token": token, "inviteToken": invite_token}),
                        "Invitation accepted.",
                    )
                else:
                    show_result(
                        self.io,
                        self.membership_controller.handleDeclineInvite({"token": token, "inviteToken": invite_token}),
                        "Invitation declined.",
                    )
