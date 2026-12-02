from __future__ import annotations

import shutil
from pathlib import Path

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.results import show_result
from scheduler.cli.session_state import SessionState
from scheduler.domain.field_rules import normalizeInviteEmail, requireGroupFileExtension, requireGroupFileSize
from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.group_file_controller import GroupFileController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.response import Response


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
                show_result(self.io, self.group_controller.handleGetMyGroups({"token": token}))
            elif choice == 2:
                self._select_group(token, self.group_controller)
            elif choice == 3:
                name = self.io.prompt_string("Group Name (or press Enter to cancel)")
                if not name:
                    self.io.print_output("Group creation cancelled.")
                    continue
                desc = self.io.prompt_string("Group Description")
                show_result(
                    self.io,
                    self.group_controller.handleCreateGroup(
                        {"token": token, "name": name, "description": desc}
                    ),
                    "Group created.",
                )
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
                self._handle_reminder_flow(token)
            elif choice == 9:
                return

    def _handle_reminder_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return
        show_result(self.io, self.membership_controller.handleGetGroupMembers({"token": token, "groupId": group_id}))
        while True:
            raw_ids = self.io.prompt_string("Target User IDs (comma-separated, or press Enter to cancel)")
            if not raw_ids:
                self.io.print_output("Email reminder cancelled.")
                return
            target_ids = [int(part.strip()) for part in raw_ids.split(",") if part.strip().isdigit()]
            if target_ids:
                break
            self.io.print_output("No valid user ids.")
        message = self.io.prompt_string("Reminder Message (or press Enter to cancel)")
        if not message:
            self.io.print_output("Email reminder cancelled.")
            return
        show_result(
            self.io,
            self.group_controller.handleSendManualReminder(
                {"token": token, "groupId": group_id, "targetUserIds": target_ids, "message": message}
            ),
            "Reminder sent.",
        )

    def _handle_edit_group_details(self, token: str, group_id: int) -> None:
        ok, groups = self._call(lambda: self.group_controller.fetchUserGroups(token))
        if not ok:
            return
        current_group = next((group for group in groups if group.groupId == group_id), None)
        if not current_group:
            self.io.print_output(f"Group ID {group_id} does not exist or you do not have access to it.")
            return

        self.io.print_output(
            "Current Group Details:\n"
            f"  Group ID:    {current_group.groupId}\n"
            f"  Group Name:  {current_group.groupName}\n"
            f"  Description: {current_group.description or '(None)'}"
        )
        self.io.print_output("Enter new values below, or leave blank (press Enter) to keep existing data.")
        name_input = self.io.prompt_string(f"Group Name [{current_group.groupName}]")
        desc_input = self.io.prompt_string(f"Group Description [{current_group.description or 'None'}]")

        updated_name = name_input or current_group.groupName
        updated_desc = desc_input if desc_input != "" else current_group.description

        if show_result(
            self.io,
            self.group_controller.handleEditGroup(
                {"token": token, "groupId": group_id, "name": updated_name, "description": updated_desc}
            ),
            "Group updated.",
        ) and self.session_state.get_active_group_id() == group_id:
            self.session_state.set_active_group_id(group_id, updated_name)

    def _handle_members_flow(self) -> None:
        token = self.session_state.get_token()
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        show_result(self.io, self.membership_controller.handleGetGroupMembers({"token": token, "groupId": group_id}))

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
            email = self.io.prompt_until_valid(
                "Invitee Email (or press Enter to cancel)",
                normalizeInviteEmail,
                allow_empty=True,
            )
            if not email:
                self.io.print_output("Invitation cancelled.")
                return
            show_result(
                self.io,
                self.membership_controller.handleSendInvite(
                    {"token": token, "groupId": group_id, "emails": [email]}
                ),
                "Invitation sent.",
            )
        elif choice == 2:
            inv_token = self.io.prompt_string("Invitation Token (or press Enter to cancel)")
            if not inv_token:
                self.io.print_output("Accept invitation cancelled.")
                return
            show_result(
                self.io,
                self.membership_controller.handleAcceptInvite({"token": token, "inviteToken": inv_token}),
                "Invitation accepted.",
            )
        elif choice == 3:
            inv_token = self.io.prompt_string("Invitation Token (or press Enter to cancel)")
            if not inv_token:
                self.io.print_output("Decline invitation cancelled.")
                return
            show_result(
                self.io,
                self.membership_controller.handleDeclineInvite({"token": token, "inviteToken": inv_token}),
                "Invitation declined.",
            )
        elif choice == 4:
            target_id = self.io.prompt_optional_int("Target User ID to remove")
            if target_id is None:
                self.io.print_output("Member removal cancelled.")
                return
            show_result(
                self.io,
                self.membership_controller.handleRemoveMember(
                    {"token": token, "groupId": group_id, "targetUserId": target_id}
                ),
                "Member removed.",
            )
        elif choice == 5:
            if show_result(
                self.io,
                self.membership_controller.handleLeaveGroup({"token": token, "groupId": group_id}),
                "You left the group.",
            ):
                self.session_state.set_active_group_id(None)

    def _handle_delete_group_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        ok, groups = self._call(lambda: self.group_controller.fetchUserGroups(token))
        if not ok:
            return
        target_group = next((group for group in groups if group.groupId == group_id), None)
        if not target_group:
            self.io.print_output(f"Group ID {group_id} does not exist or has already been deleted.")
            self.session_state.set_active_group_id(None)
            return

        self.io.print_output(
            f"WARNING: Deleting '{target_group.groupName}' (ID: {target_group.groupId}) is permanent.\n"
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

        if show_result(
            self.io,
            self.group_controller.handleDeleteGroup({"token": token, "groupId": group_id}),
            "Group deleted.",
        ):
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
                path_text = self.io.prompt_string("Local File Path (or press Enter to cancel)")
                if not path_text:
                    self.io.print_output("File upload cancelled.")
                    continue
                path = Path(path_text)
                try:
                    requireGroupFileExtension(path.name)
                except ValueError as error:
                    self.io.print_output(str(error))
                    continue
                try:
                    file_bytes = path.read_bytes()
                except OSError as error:
                    self.io.print_output(str(error))
                    continue
                try:
                    requireGroupFileSize(len(file_bytes))
                except ValueError as error:
                    self.io.print_output(str(error))
                    continue
                show_result(
                    self.io,
                    self.file_controller.handleUploadFile(
                        {
                            "token": token,
                            "groupId": group_id,
                            "fileName": path.name,
                            "fileBytes": file_bytes,
                        }
                    ),
                    "File uploaded.",
                )
            elif choice == 2:
                self._download_file(token, group_id)
            elif choice == 3:
                self._delete_file(token, group_id)
            elif choice == 4:
                return

    def _download_file(self, token: str, group_id: int) -> None:
        ok, files = self._call(lambda: self.file_controller.fetchGroupFiles(token, group_id))
        if not ok:
            return
        if not files:
            self.io.print_output(f"No files attached to Group {group_id}.")
            return
        show_result(self.io, self.file_controller.handleGetGroupFiles({"token": token, "groupId": group_id}))
        file_id = self.io.prompt_optional_int("File ID to download")
        if file_id is None:
            self.io.print_output("File download cancelled.")
            return
        dest = self.io.prompt_string("Destination File Path (or press Enter to cancel)")
        if not dest:
            self.io.print_output("File download cancelled.")
            return
        result = self.file_controller.handleDownloadFile({"token": token, "fileId": file_id})
        if result.status != Response.OK:
            self.io.print_output(result.message or result.status)
            return
        try:
            shutil.copyfile(result.data["path"], dest)
        except OSError as error:
            self.io.print_output(str(error))
            return
        self.io.print_output(f"Saved {result.data['fileName']} to {dest}.")

    def _delete_file(self, token: str, group_id: int) -> None:
        ok, files = self._call(lambda: self.file_controller.fetchGroupFiles(token, group_id))
        if not ok:
            return
        if not files:
            self.io.print_output(f"No files attached to Group {group_id}.")
            return
        show_result(self.io, self.file_controller.handleGetGroupFiles({"token": token, "groupId": group_id}))
        file_id = self.io.prompt_optional_int("File ID to delete")
        if file_id is None:
            self.io.print_output("File deletion cancelled.")
            return
        show_result(
            self.io,
            self.file_controller.handleDeleteFile({"token": token, "fileId": file_id}),
            "File deleted.",
        )
