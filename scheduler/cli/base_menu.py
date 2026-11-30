from __future__ import annotations

from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController


class BaseMenu:
    def __init__(self, io: ConsoleIO, session_state: SessionState) -> None:
        self.io = io
        self.session_state = session_state

    def _select_group(self, token: str, group_controller: GroupController) -> int | None:
        groups = group_controller.fetch_user_groups(token)
        if not groups:
            self.io.print_output("You are not currently a member of any groups.")
            return None

        name_counts: dict[str, int] = {}
        for g in groups:
            name_counts[g.group_name] = name_counts.get(g.group_name, 0) + 1

        self.io.print_output("Available Groups:")
        for g in groups:
            desc_text = (
                f" - Description: {g.description}"
                if (name_counts[g.group_name] > 1 or g.description)
                else ""
            )
            self.io.print_output(f"  [ID: {g.group_id}] {g.group_name}{desc_text}")
        self.io.print_output("")

        group_id = self.io.prompt_optional_int("Enter Group ID to select")
        if group_id is None:
            self.io.print_output("Group selection cancelled.")
            return None

        selected = next((g for g in groups if g.group_id == group_id), None)
        if not selected:
            self.io.print_output(f"Group ID {group_id} does not exist.")
            return None

        self.session_state.set_active_group_id(selected.group_id, selected.group_name)
        self.io.print_output(f"Active group set to '{selected.group_name}' (ID: {selected.group_id}).")
        return selected.group_id

    def _ensure_active_group(self, token: str, group_controller: GroupController) -> int | None:
        group_id = self.session_state.get_active_group_id()
        if group_id is None:
            return self._select_group(token, group_controller)
        return group_id
