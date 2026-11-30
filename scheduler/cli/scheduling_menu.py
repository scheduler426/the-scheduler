from __future__ import annotations

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.meeting_controller import MeetingController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.notification_controller import NotificationController
from scheduler.controllers.scheduling_controller import SchedulingController
from scheduler.controllers.vote_controller import VoteController


class SchedulingMenu(BaseMenu):
    def __init__(
        self,
        io: ConsoleIO,
        session_state: SessionState,
        scheduling_controller: SchedulingController,
        meeting_controller: MeetingController,
        group_controller: GroupController,
        membership_controller: MembershipController,
    ) -> None:
        super().__init__(io, session_state)
        self.scheduling_controller = scheduling_controller
        self.meeting_controller = meeting_controller
        self.group_controller = group_controller
        self.membership_controller = membership_controller

    def show(self) -> None:
        while self.session_state.is_authenticated():
            self.io.print_output("=== Scheduling & Meetings Menu ===")
            choice = self.io.prompt_choice(
                [
                    "Meeting Polls & Suggestions",
                    "My Scheduled Meetings",
                    "Back to Main Menu",
                ]
            )
            if choice == 1:
                self._handle_poll_flow()
            elif choice == 2:
                self._handle_meetings_flow()
            elif choice == 3:
                return

    def _handle_poll_flow(self) -> None:
        token = self.session_state.get_token()
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        has_poll, active_poll, poll_summary = self.scheduling_controller.handle_get_active_poll_details(
            token, group_id
        )
        self.io.print_output(poll_summary)

        choice = self.io.prompt_choice(
            [
                "Generate Meeting Suggestions",
                "Vote on Meeting Suggestion",
                "Retrieve Poll Vote Status",
                "Reset Meeting Suggestions / Poll",
                "Finalize Meeting Time",
                "Back",
            ]
        )
        if choice == 1:
            start = self.io.prompt_optional_date_time("Window Start")
            if start is None:
                self.io.print_output("Suggestion generation cancelled.")
                return
            end = self.io.prompt_optional_date_time("Window End")
            if end is None:
                self.io.print_output("Suggestion generation cancelled.")
                return
            duration = self.io.prompt_optional_int("Duration (minutes)")
            if duration is None:
                self.io.print_output("Suggestion generation cancelled.")
                return
            cadence = self.io.prompt_string("Cadence (e.g., ONCE, WEEKLY, or press Enter to cancel)")
            if not cadence:
                self.io.print_output("Suggestion generation cancelled.")
                return
            self.io.print_output(
                self.scheduling_controller.handle_generate_suggestions(
                    token, group_id, start, end, duration, cadence
                )
            )
        elif choice == 2:
            if not has_poll or not active_poll:
                self.io.print_output("No active poll exists to vote on. Generate suggestions first.")
                return
            slots = getattr(active_poll, "suggested_slots", [])
            if not slots:
                self.io.print_output("No suggested time slots are available to vote on.")
                return

            poll_id = active_poll.poll_id
            pref_map = {1: "Yes", 2: "If need be", 3: "Can't make it"}

            self.io.print_output(
                f"Voting on Poll [ID: {poll_id}] ({len(slots)} suggested time slot(s)).\n"
                "Please select your preference for each option below:"
            )
            for idx, slot in enumerate(slots, start=1):
                self.io.print_output(
                    f"Option {idx} of {len(slots)}: [Slot ID: {slot.slot_id}] "
                    f"{slot.start_time} to {slot.end_time} ({slot.cadence})"
                )
                pref_idx = self.io.prompt_choice(
                    [
                        "Yes",
                        "If need be",
                        "Can't make it",
                        "Back (Cancel Voting)",
                    ]
                )
                if pref_idx == 4:
                    self.io.print_output("Voting cancelled. Returning to poll menu.")
                    return
                self.io.print_output(
                    self.scheduling_controller.handle_cast_vote(
                        token, poll_id, slot.slot_id, pref_map[pref_idx]
                    )
                )

            self.io.print_output("All votes submitted! Returning to poll menu.")
        elif choice == 3:
            if not has_poll or not active_poll:
                self.io.print_output("No active poll exists for this group.")
                return
            self.io.print_output(self.scheduling_controller.format_poll_details(active_poll))
            self.io.print_output(self.scheduling_controller.handle_get_poll_status(token, active_poll.poll_id))

            status = self.scheduling_controller.fetch_poll_status(token, active_poll.poll_id)
            pending_emails = status.get("pending_voters", []) if status else []
            if not pending_emails:
                return

            follow_choice = self.io.prompt_choice(
                [
                    "Send Email Reminder to Pending Voters",
                    "Back",
                ]
            )
            if follow_choice == 1:
                members = self.membership_controller.fetch_group_members(token, group_id)
                target_ids = [m.user_id for m in members if m.email in pending_emails]
                if not target_ids:
                    self.io.print_output("Could not match pending voter emails to group member IDs.")
                    return
                default_msg = f"Reminder: Please submit your availability vote for Poll {active_poll.poll_id}."
                custom_msg = self.io.prompt_string(
                    f"Reminder Message (leave blank for default: '{default_msg}')"
                )
                msg = custom_msg or default_msg
                self.io.print_output(
                    self.group_controller.handle_send_manual_reminder(token, group_id, target_ids, msg)
                )
        elif choice == 4:
            self.io.print_output(self.scheduling_controller.handle_reset_poll(token, group_id))
        elif choice == 5:
            if not has_poll or not active_poll:
                self.io.print_output("No active poll exists to finalize.")
                return
            status = self.scheduling_controller.fetch_poll_status(token, active_poll.poll_id)
            self.io.print_output(self.scheduling_controller.format_poll_details(active_poll, status))
            suggestion_id = self.io.prompt_optional_int("Winning Suggestion Slot ID")
            if suggestion_id is None:
                self.io.print_output("Meeting finalization cancelled.")
                return
            self.io.print_output(
                self.scheduling_controller.handle_finalize_meeting(token, group_id, suggestion_id)
            )

    def _handle_meetings_flow(self) -> None:
        token = self.session_state.get_token()
        choice = self.io.prompt_choice(
            [
                "Retrieve My Scheduled Meetings",
                "Export Meeting to .ics",
                "Share Meeting via Email (.ics)",
                "Set Meeting Reminder",
                "Report Scheduling Conflict",
                "Cancel Meeting",
                "Back",
            ]
        )
        if choice == 1:
            self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
        elif choice == 2:
            self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
            meeting_id = self.io.prompt_optional_int("Meeting Slot ID")
            if meeting_id is None:
                self.io.print_output("Export cancelled.")
                return
            dest = self.io.prompt_string("Destination .ics Path (or press Enter to cancel)")
            if not dest:
                self.io.print_output("Export cancelled.")
                return
            self.io.print_output(self.meeting_controller.handle_export_ics(token, meeting_id, dest))
        elif choice == 3:
            meetings = self.meeting_controller.fetch_user_meetings(token)
            if not meetings:
                self.io.print_output("No scheduled meetings found to share.")
                return
            self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
            share_scope = self.io.prompt_choice(
                [
                    "Share All Scheduled Meetings",
                    "Share a Single Meeting",
                    "Cancel",
                ]
            )
            if share_scope == 1:
                recipient = self.io.prompt_string("Recipient Email (or press Enter to cancel)")
                if not recipient:
                    self.io.print_output("Share cancelled.")
                    return
                self.io.print_output(self.meeting_controller.handle_share_all_meetings(token, recipient))
            elif share_scope == 2:
                meeting_id = self.io.prompt_optional_int("Meeting Slot ID")
                if meeting_id is None:
                    self.io.print_output("Share cancelled.")
                    return
                recipient = self.io.prompt_string("Recipient Email (or press Enter to cancel)")
                if not recipient:
                    self.io.print_output("Share cancelled.")
                    return
                self.io.print_output(self.meeting_controller.handle_share_meeting(token, meeting_id, recipient))
        elif choice == 4:
            self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
            meeting_id = self.io.prompt_optional_int("Meeting Slot ID")
            if meeting_id is None:
                self.io.print_output("Reminder setup cancelled.")
                return
            remind_at = self.io.prompt_optional_date_time("Reminder Date & Time")
            self.io.print_output(self.meeting_controller.handle_set_reminder(token, meeting_id, remind_at))

        elif choice == 5:
            self._handle_report_conflict_flow(token)
        elif choice == 6:
            self._handle_cancel_meeting_flow(token)
    
    def _handle_report_conflict_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        meetings = self.meeting_controller.fetch_user_meetings(token)
        if not meetings:
            self.io.print_output("No scheduled meetings found to report a conflict for.")
            return

        self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
        meeting_id = self.io.prompt_optional_int("Meeting Slot ID with conflict")
        if not any(m.slot_id == meeting_id for m in meetings):
            self.io.print_output(f"Meeting Slot ID {meeting_id} does not exist.")
            return

        members = self.membership_controller.fetch_group_members(token, group_id)
        target_ids = [m.user_id for m in members]
        message = self.io.prompt_string("Conflict Reason / Message")
        self.io.print_output(
            self.group_controller.handle_report_conflict(token, group_id, meeting_id, target_ids, message)
        )
    
    def _handle_cancel_meeting_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        meetings = self.meeting_controller.fetch_user_meetings(token)
        if not meetings:
            self.io.print_output("No scheduled meetings found to cancel.")
            return

        self.io.print_output(self.meeting_controller.handle_get_my_meetings(token))
        meeting_id = self.io.prompt_optional_int("Meeting Slot ID to cancel")
        target_meeting = next((m for m in meetings if m.slot_id == meeting_id), None)
        if not target_meeting:
            self.io.print_output(f"Meeting Slot ID {meeting_id} does not exist.")
            return

        self.io.print_output(
            f"WARNING: You are about to cancel Meeting [Slot ID: {target_meeting.slot_id}] "
            f"({target_meeting.start_time} to {target_meeting.end_time})."
        )
        confirm = self.io.prompt_choice(
            [
                "Yes, cancel this meeting",
                "No, keep meeting",
            ]
        )
        if confirm != 1:
            self.io.print_output("Meeting cancellation aborted.")
            return

        self.io.print_output(
            self.group_controller.handle_cancel_meeting(token, group_id, meeting_id)
        )
