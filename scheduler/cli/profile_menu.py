from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.auth_controller import AuthController
from scheduler.controllers.availability_controller import AvailabilityController
from scheduler.controllers.user_controller import UserController


@dataclass
class TimeSlot:
    slot_id: int
    start_time: datetime
    end_time: datetime
    cadence: str


class ProfileMenu(BaseMenu):
    def __init__(
        self,
        io: ConsoleIO,
        session_state: SessionState,
        user_controller: UserController,
        auth_controller: AuthController,
    ) -> None:
        super().__init__(io, session_state)
        self.user_controller = user_controller
        self.auth_controller = auth_controller

    def show(self) -> None:
        while self.session_state.is_authenticated():
            self.io.print_output("=== Profile & Availability Menu ===")
            choice = self.io.prompt_choice(
                [
                    "View and Update Profile Details",
                    "Manage Availability Schedule",
                    "Delete My Account",
                    "Back to Main Menu",
                ]
            )
            token = self.session_state.get_token()
            if choice == 1:
                self._handle_view_and_update_profile(token)
            elif choice == 2:
                self._handle_schedule_flow()
            elif choice == 3:
                if self._handle_delete_account_flow(token):
                    return
            elif choice == 4:
                return

    def _handle_view_and_update_profile(self, token: str) -> None:
        success, current_data, message = self.user_controller.handle_get_profile(token)
        self.io.print_output(message)
        if not success or not current_data:
            return

        self.io.print_output("Enter new values below, or leave blank (press Enter) to keep existing data.")
        email_input = self.io.prompt_string(f"Email [{current_data['email']}]")
        first_name_input = self.io.prompt_string(f"First Name [{current_data['first_name']}]")
        last_name_input = self.io.prompt_string(f"Last Name [{current_data['last_name']}]")
        desc_input = self.io.prompt_string(f"Bio / Description [{current_data['description'] or 'None'}]")

        new_password = ""
        while True:
            pwd_first = self.io.prompt_password("New Password (leave blank to keep current)")
            if not pwd_first:
                break
            pwd_confirm = self.io.prompt_password("Confirm New Password")
            if pwd_first == pwd_confirm:
                new_password = pwd_first
                break
            self.io.print_output("Passwords do not match. Please try again or leave blank to skip.")

        updated_email = email_input or current_data["email"]
        updated_first = first_name_input or current_data["first_name"]
        updated_last = last_name_input or current_data["last_name"]
        updated_desc = desc_input if desc_input != "" else current_data["description"]

        self.io.print_output(
            self.user_controller.handle_update_profile(
                token, updated_email, updated_first, updated_last, updated_desc, new_password
            )
        )

    def _handle_schedule_flow(self) -> None:
        token = self.session_state.get_token()
        while self.session_state.is_authenticated():
            choice = self.io.prompt_choice(
                [
                    "View Availability Schedule",
                    "Edit Availability Schedule (Add / Remove Slots)",
                    "Clear Availability Schedule",
                    "Import External .ics Calendar",
                    "Back",
                ]
            )
            if choice == 1:
                self.io.print_output(self.user_controller.handle_get_schedule(token))
            elif choice == 2:
                self._handle_manual_edit_schedule(token)
            elif choice == 3:
                self.io.print_output(self.user_controller.handle_update_schedule(token, []))
            elif choice == 4:
                self._handle_ics_import_flow()
            elif choice == 5:
                return

    def _handle_manual_edit_schedule(self, token: str) -> None:
        slots = list(self.user_controller.fetch_schedule_slots(token))
        while True:
            self.io.print_output("=== Edit Availability Schedule ===")
            if not slots:
                self.io.print_output("Current Slots: (None)")
            else:
                for idx, slot in enumerate(slots, start=1):
                    self.io.print_output(
                        f"  [{idx}] {slot.start_time} to {slot.end_time} ({slot.cadence})"
                    )

            action = self.io.prompt_choice(
                [
                    "Add Available Time Slot",
                    "Remove a Time Slot",
                    "Save Changes",
                    "Cancel Without Saving",
                ]
            )
            if action == 1:
                start_time = self.io.prompt_optional_date_time("Start Date & Time")
                if start_time is None:
                    self.io.print_output("Add time slot cancelled.")
                    continue
                end_time = self.io.prompt_optional_date_time("End Date & Time")
                if end_time is None:
                    self.io.print_output("Add time slot cancelled.")
                    continue
                if end_time <= start_time:
                    self.io.print_output("End time must be after start time.")
                    continue
                cadence_idx = self.io.prompt_choice(["ONCE", "WEEKLY", "Cancel"])
                if cadence_idx == 3:
                    self.io.print_output("Add time slot cancelled.")
                    continue
                cadence = "ONCE" if cadence_idx == 1 else "WEEKLY"
                next_id = max((s.slot_id for s in slots), default=0) + 1
                slots.append(
                    TimeSlot(
                        slot_id=next_id,
                        start_time=start_time,
                        end_time=end_time,
                        cadence=cadence,
                    )
                )
            elif action == 2:
                if not slots:
                    self.io.print_output("No slots available to remove.")
                    continue
                slot_num = self.io.prompt_optional_int(f"Enter slot number to remove (1-{len(slots)})")
                if slot_num is None:
                    self.io.print_output("Slot removal cancelled.")
                    continue
                if 1 <= slot_num <= len(slots):
                    removed = slots.pop(slot_num - 1)
                    self.io.print_output(f"Removed {removed.start_time} to {removed.end_time}.")
                else:
                    self.io.print_output("Invalid slot number.")
            elif action == 3:
                self.io.print_output(self.user_controller.handle_update_schedule(token, slots))
                return
            elif action == 4:
                self.io.print_output("Schedule changes discarded.")
                return

    def _handle_delete_account_flow(self, token: str) -> bool:
        self.io.print_output(
            "WARNING: Deleting your account is permanent and cannot be undone.\n"
            "  - All profile details and availability schedules will be erased.\n"
            "  - You will be removed from all groups and active meeting polls.\n"
            "  - You will no longer be able to log in with this account."
        )
        confirm_choice = self.io.prompt_choice(
            [
                "Yes, permanently delete my account",
                "Cancel",
            ]
        )
        if confirm_choice != 1:
            self.io.print_output("Account deletion cancelled.")
            return False

        password = self.io.prompt_password("Enter your password to confirm deletion (or press Enter to cancel)")
        if not password:
            self.io.print_output("Account deletion cancelled.")
            return False

        result = self.user_controller.handle_delete_account(token, password)
        self.io.print_output(result)
        if "deleted" in result.lower():
            self.session_state.clear()
            return True
        return False

    def _handle_ics_import_flow(self) -> None:
        token = self.session_state.get_token()
        file_path = self.io.prompt_string("Path to .ics file (or press Enter to cancel)")
        if not file_path:
            self.io.print_output(".ics import cancelled.")
            return
        self.io.print_output(self.user_controller.handle_upload_ics(token, file_path))
