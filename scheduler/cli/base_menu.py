from __future__ import annotations

from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController
from scheduler.services.authentication_service import AuthenticationError


class BaseMenu:
    def __init__(self, io: ConsoleIO, session_state: SessionState) -> None:
        self.io = io
        self.session_state = session_state

    def _call(self, action):
        """Run a fetch that raises. Return (False, None) after printing a known error."""
        try:
            return True, action()
        except (AuthenticationError, PermissionError, LookupError, ValueError) as error:
            self.io.print_output(str(error))
            return False, None

    def _select_group(self, token: str, group_controller: GroupController) -> int | None:
        ok, groups = self._call(lambda: group_controller.fetchUserGroups(token))
        if not ok:
            return None
        if not groups:
            self.io.print_output("You are not currently a member of any groups.")
            return None

        name_counts: dict[str, int] = {}
        for group in groups:
            name_counts[group.groupName] = name_counts.get(group.groupName, 0) + 1

        self.io.print_output("Available Groups:")
        for group in groups:
            desc_text = (
                f" - Description: {group.description}"
                if (name_counts[group.groupName] > 1 or group.description)
                else ""
            )
            self.io.print_output(f"  [ID: {group.groupId}] {group.groupName}{desc_text}")
        self.io.print_output("")

        group_id = self.io.prompt_optional_int("Enter Group ID to select")
        if group_id is None:
            self.io.print_output("Group selection cancelled.")
            return None

        selected = next((group for group in groups if group.groupId == group_id), None)
        if not selected:
            self.io.print_output(f"Group ID {group_id} does not exist.")
            return None

        self.session_state.set_active_group_id(selected.groupId, selected.groupName)
        self.io.print_output(f"Active group set to '{selected.groupName}' (ID: {selected.groupId}).")
        return selected.groupId

    def _ensure_active_group(self, token: str, group_controller: GroupController) -> int | None:
        group_id = self.session_state.get_active_group_id()
        if group_id is None:
            return self._select_group(token, group_controller)
        return group_id
