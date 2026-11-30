from __future__ import annotations

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.group_file_controller import GroupFileController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.notification_controller import NotificationController


class GroupMenu(BaseMenu):
    def __init__(
        self,
        io: ConsoleIO,
        session_state: SessionState,
        group_controller: GroupController,
        membership_controller: MembershipController,
        file_controller: GroupFileController,
    ) -> None:
        super().__init__(io, session_state)
        self.group_controller = group_controller
        self.membership_controller = membership_controller
        self.file_controller = file_controller

    def show(self) -> None:
        while self.session_state.is_authenticated():
            active_id = self.session_state.get_active_group_id()
            active_name = self.session_state.get_active_group_name()
            if active_id is not None:
                name_part = f"{active_name} " if active_name else ""
                active_label = f"{name_part}(ID: {active_id})"
            else:
                active_label = "None selected"
            self.io.print_output(f"=== Group Management Menu ===\nActive Group: {active_label}")

            choice = self.io.prompt_choice(
                [
                    "Retrieve My Groups",
                    "Select Group",
                    "Create New Group",
                    "Edit Active Group Details",
                    "Delete Active Group",
                    "Manage Group Members & Invites",
                    "Manage Group Files",
                    "Send Email Reminder to Group Members",
                    "Back to Main Menu",
                ]
            )
            token = self.session_state.get_token()
            if choice == 1:
                self.io.print_output(self.group_controller.handle_get_my_groups(token))
            elif choice == 2:
                self._select_group(token, self.group_controller)
            elif choice == 3:
                name = self.io.prompt_string("Group Name (or press Enter to cancel)")
                if not name:
                    self.io.print_output("Group creation cancelled.")
                    continue
                desc = self.io.prompt_string("Group Description")
                self.io.print_output(self.group_controller.handle_create_group(token, name, desc))
            elif choice == 4:
                group_id = self._ensure_active_group(token, self.group_controller)
                if group_id is not None:
                    self._handle_edit_group_details(token, group_id)
            elif choice == 5:
                self._handle_delete_group_flow(token)
            elif choice == 6:
                self._handle_members_flow()
            elif choice == 7:
                self._handle_files_flow()
            elif choice == 8:
                group_id = self._ensure_active_group(token, self.group_controller)
                if group_id is not None:
                    self.io.print_output(self.membership_controller.handle_get_group_members(token, group_id))
                    raw_ids = self.io.prompt_string("Target User IDs (comma-separated, or press Enter to cancel)")
                    if not raw_ids:
                        self.io.print_output("Email reminder cancelled.")
                        continue
                    target_ids = [int(x.strip()) for x in raw_ids.split(",") if x.strip().isdigit()]
                    msg = self.io.prompt_string("Reminder Message (or press Enter to cancel)")
                    if not msg:
                        self.io.print_output("Email reminder cancelled.")
                        continue
                    self.io.print_output(
                        self.group_controller.handle_send_manual_reminder(token, group_id, target_ids, msg)
                    )
            elif choice == 9:
                return

    def _handle_edit_group_details(self, token: str, group_id: int) -> None:
        groups = self.group_controller.fetch_user_groups(token)
        current_group = next((g for g in groups if g.group_id == group_id), None)
        if not current_group:
            self.io.print_output(f"Group ID {group_id} does not exist or you do not have access to it.")
            return

        self.io.print_output(
            "Current Group Details:\n"
            f"  Group ID:    {current_group.group_id}\n"
            f"  Group Name:  {current_group.group_name}\n"
            f"  Description: {current_group.description or '(None)'}"
        )
        self.io.print_output("Enter new values below, or leave blank (press Enter) to keep existing data.")
        name_input = self.io.prompt_string(f"Group Name [{current_group.group_name}]")
        desc_input = self.io.prompt_string(f"Group Description [{current_group.description or 'None'}]")

        updated_name = name_input or current_group.group_name
        updated_desc = desc_input if desc_input != "" else current_group.description

        result = self.group_controller.handle_edit_group(token, group_id, updated_name, updated_desc)
        self.io.print_output(result)
        if "updated" in result.lower() and self.session_state.get_active_group_id() == group_id:
            self.session_state.set_active_group_id(group_id, updated_name)

    def _handle_members_flow(self) -> None:
        token = self.session_state.get_token()
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        self.io.print_output(self.membership_controller.handle_get_group_members(token, group_id))

        choice = self.io.prompt_choice(
            [
                "Invite User via Email",
                "Accept Group Invitation",
                "Decline Group Invitation",
                "Remove Member from Group",
                "Leave Group",
                "Back",
            ]
        )
        if choice == 1:
            email = self.io.prompt_string("Invitee Email (or press Enter to cancel)")
            if not email:
                self.io.print_output("Invitation cancelled.")
                return
            self.io.print_output(self.membership_controller.handle_send_invite(token, group_id, email))
        elif choice == 2:
            inv_token = self.io.prompt_string("Invitation Token (or press Enter to cancel)")
            if not inv_token:
                self.io.print_output("Accept invitation cancelled.")
                return
            self.io.print_output(self.membership_controller.handle_accept_invite(token, inv_token))
        elif choice == 3:
            inv_token = self.io.prompt_string("Invitation Token (or press Enter to cancel)")
            if not inv_token:
                self.io.print_output("Decline invitation cancelled.")
                return
            self.io.print_output(self.membership_controller.handle_decline_invite(token, inv_token))
        elif choice == 4:
            target_id = self.io.prompt_optional_int("Target User ID to remove")
            if target_id is None:
                self.io.print_output("Member removal cancelled.")
                return
            self.io.print_output(self.membership_controller.handle_remove_member(token, group_id, target_id))
        elif choice == 5:
            self.io.print_output(self.membership_controller.handle_leave_group(token, group_id))
            self.session_state.set_active_group_id(None)

    def _handle_delete_group_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        groups = self.group_controller.fetch_user_groups(token)
        target_group = next((g for g in groups if g.group_id == group_id), None)
        if not target_group:
            self.io.print_output(f"Group ID {group_id} does not exist or has already been deleted.")
            self.session_state.set_active_group_id(None)
            return

        self.io.print_output(
            f"WARNING: Deleting '{target_group.group_name}' (ID: {target_group.group_id}) is permanent.\n"
            "All members will be dismissed and all group files, polls, and meetings will be erased."
        )
        confirm = self.io.prompt_choice(
            [
                "Yes, permanently delete this group",
                "Cancel",
            ]
        )
        if confirm != 1:
            self.io.print_output("Group deletion cancelled.")
            return

        result = self.group_controller.handle_delete_group(token, group_id)
        self.io.print_output(result)
        if "deleted" in result.lower():
            self.session_state.set_active_group_id(None)

    def _handle_files_flow(self) -> None:
        token = self.session_state.get_token()
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return
        while self.session_state.is_authenticated():
            choice = self.io.prompt_choice(
                ["Upload File (.txt, .pdf, .docx)", "Download File", "Delete File", "Back"]
            )
            if choice == 1:
                path = self.io.prompt_string("Local File Path (or press Enter to cancel)")
                if not path:
                    self.io.print_output("File upload cancelled.")
                    continue
                self.io.print_output(self.file_controller.handle_upload_file(token, group_id, path))
            elif choice == 2:
                files = self.file_controller.fetch_group_files(token, group_id)
                if not files:
                    self.io.print_output(f"No files attached to Group {group_id}.")
                    continue
                self.io.print_output(self.file_controller.handle_get_group_files(token, group_id))
                file_id = self.io.prompt_optional_int("File ID to download")
                if file_id is None:
                    self.io.print_output("File download cancelled.")
                    continue
                dest = self.io.prompt_string("Destination File Path (or press Enter to cancel)")
                if not dest:
                    self.io.print_output("File download cancelled.")
                    continue
                self.io.print_output(self.file_controller.handle_download_file(token, group_id, file_id, dest))
            elif choice == 3:
                files = self.file_controller.fetch_group_files(token, group_id)
                if not files:
                    self.io.print_output(f"No files attached to Group {group_id}.")
                    continue
                self.io.print_output(self.file_controller.handle_get_group_files(token, group_id))
                file_id = self.io.prompt_optional_int("File ID to delete")
                if file_id is None:
                    self.io.print_output("File deletion cancelled.")
                    continue
                self.io.print_output(self.file_controller.handle_delete_file(token, group_id, file_id))
            elif choice == 4:
                return
