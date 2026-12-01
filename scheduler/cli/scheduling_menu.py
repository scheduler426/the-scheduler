from __future__ import annotations

from pathlib import Path

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.results import show_result
from scheduler.cli.session_state import SessionState
from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.meeting_controller import MeetingController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.response import Response
from scheduler.controllers.scheduling_controller import SchedulingController
from scheduler.domain.field_rules import (
    requireCadence,
    requireConflictReason,
    requireDeliverableEmail,
    requirePositiveCount,
    requireWindowEnd,
)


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

        details = self.scheduling_controller.handleGetActivePollDetails({"token": token, "groupId": group_id})
        if details.status != Response.OK:
            self.io.print_output(details.message or details.status)
            return
        poll = details.data["poll"] if details.data else None
        summary = details.data["summary"] if details.data else "This group has no active poll."
        self.io.print_output(summary)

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
            self._generate_suggestions(token, group_id)
        elif choice == 2:
            self._vote(token, poll)
        elif choice == 3:
            self._show_poll_status(token, group_id, poll)
        elif choice == 4:
            show_result(
                self.io,
                self.scheduling_controller.handleResetPoll({"token": token, "groupId": group_id}),
                "Poll reset.",
            )
        elif choice == 5:
            self._finalize(token, group_id, poll)

    def _generate_suggestions(self, token: str, group_id: int) -> None:
        start = self.io.prompt_optional_date_time("Window Start")
        if start is None:
            self.io.print_output("Suggestion generation cancelled.")
            return
        end = self.io.prompt_optional_date_time(
            "Window End",
            validate=lambda value: requireWindowEnd(start, value),
        )
        if end is None:
            self.io.print_output("Suggestion generation cancelled.")
            return
        duration = self.io.prompt_optional_int("Duration (minutes)", validate=requirePositiveCount)
        if duration is None:
            self.io.print_output("Suggestion generation cancelled.")
            return
        cadence = self.io.prompt_until_valid(
            "Cadence (once, daily, or weekly, or press Enter to cancel)",
            requireCadence,
            allow_empty=True,
        )
        if not cadence:
            self.io.print_output("Suggestion generation cancelled.")
            return
        show_result(
            self.io,
            self.scheduling_controller.handleGenerateSuggestions(
                {
                    "token": token,
                    "groupId": group_id,
                    "windowStart": start,
                    "windowEnd": end,
                    "durationMinutes": duration,
                    "cadence": cadence,
                }
            ),
            "Suggestions generated.",
        )

    def _vote(self, token: str, poll: dict | None) -> None:
        if not poll:
            self.io.print_output("No active poll exists to vote on. Generate suggestions first.")
            return
        slots = poll.get("suggestions") or []
        if not slots:
            self.io.print_output("No suggested time slots are available to vote on.")
            return

        poll_id = poll["pollId"]
        pref_map = {1: "Yes", 2: "If need be", 3: "Can't make it"}
        self.io.print_output(
            f"Voting on Poll [ID: {poll_id}] ({len(slots)} suggested time slot(s)).\n"
            "Please select your preference for each option below:"
        )
        for idx, slot in enumerate(slots, start=1):
            self.io.print_output(
                f"Option {idx} of {len(slots)}: [Suggestion ID: {slot['suggestionId']}] "
                f"{slot['startTime']} to {slot['endTime']} ({slot['cadence']})"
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
            show_result(
                self.io,
                self.scheduling_controller.handleCastVote(
                    {
                        "token": token,
                        "pollId": poll_id,
                        "choices": [{"suggestionId": slot["suggestionId"], "preference": pref_map[pref_idx]}],
                    }
                ),
                "Vote saved.",
            )
        self.io.print_output("All votes submitted! Returning to poll menu.")

    def _show_poll_status(self, token: str, group_id: int, poll: dict | None) -> None:
        if not poll:
            self.io.print_output("No active poll exists for this group.")
            return
        ok, active_poll = self._call(lambda: self.scheduling_controller.fetchActivePoll(token, group_id))
        if not ok or active_poll is None:
            self.io.print_output("No active poll exists for this group.")
            return
        ok, status = self._call(lambda: self.scheduling_controller.fetchPollStatus(token, active_poll.pollId))
        if not ok:
            return
        self.io.print_output(self.scheduling_controller.formatPollDetails(active_poll, status))
        show_result(self.io, self.scheduling_controller.handleGetPollStatus({"token": token, "groupId": group_id}))

        pending_emails = [member["email"] for member in status.get("unvotedMembers", [])]
        if not pending_emails:
            return
        follow_choice = self.io.prompt_choice(["Send Email Reminder to Pending Voters", "Back"])
        if follow_choice != 1:
            return
        ok, members = self._call(lambda: self.membership_controller.fetchGroupMembers(token, group_id))
        if not ok:
            return
        target_ids = [member.userId for member in members if member.email in pending_emails]
        if not target_ids:
            self.io.print_output("Could not match pending voter emails to group member IDs.")
            return
        default_msg = f"Reminder: Please submit your availability vote for Poll {active_poll.pollId}."
        custom_msg = self.io.prompt_string(f"Reminder Message (leave blank for default: '{default_msg}')")
        show_result(
            self.io,
            self.group_controller.handleSendManualReminder(
                {
                    "token": token,
                    "groupId": group_id,
                    "targetUserIds": target_ids,
                    "message": custom_msg or default_msg,
                }
            ),
            "Reminder sent.",
        )

    def _finalize(self, token: str, group_id: int, poll: dict | None) -> None:
        if not poll:
            self.io.print_output("No active poll exists to finalize.")
            return
        ok, active_poll = self._call(lambda: self.scheduling_controller.fetchActivePoll(token, group_id))
        if not ok or active_poll is None:
            self.io.print_output("No active poll exists to finalize.")
            return
        ok, status = self._call(lambda: self.scheduling_controller.fetchPollStatus(token, active_poll.pollId))
        if not ok:
            return
        self.io.print_output(self.scheduling_controller.formatPollDetails(active_poll, status))
        suggestion_id = self.io.prompt_optional_int("Winning Suggestion ID")
        if suggestion_id is None:
            self.io.print_output("Meeting finalization cancelled.")
            return
        show_result(
            self.io,
            self.scheduling_controller.handleFinalizeMeeting(
                {"token": token, "groupId": group_id, "suggestionId": suggestion_id}
            ),
            "Meeting finalized.",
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
            show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token}))
        elif choice == 2:
            self._export_meeting(token)
        elif choice == 3:
            self._share_meetings(token)
        elif choice == 4:
            self._set_reminder(token)
        elif choice == 5:
            self._handle_report_conflict_flow(token)
        elif choice == 6:
            self._handle_cancel_meeting_flow(token)

    def _prompt_meeting_id(self, meetings, label: str) -> int | None:
        valid_ids = {meeting.meetingId for meeting in meetings}
        while True:
            meeting_id = self.io.prompt_optional_int(label)
            if meeting_id is None or meeting_id in valid_ids:
                return meeting_id
            self.io.print_output(f"Meeting ID {meeting_id} does not exist.")

    def _export_meeting(self, token: str) -> None:
        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to export.")
            return
        if not show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token})):
            return
        meeting_id = self._prompt_meeting_id(meetings, "Meeting ID")
        if meeting_id is None:
            self.io.print_output("Export cancelled.")
            return
        dest = self.io.prompt_string("Destination .ics Path (or press Enter to cancel)")
        if not dest:
            self.io.print_output("Export cancelled.")
            return
        result = self.meeting_controller.handleExportIcs({"token": token, "meetingId": meeting_id})
        if result.status != Response.OK:
            self.io.print_output(result.message or result.status)
            return
        try:
            Path(dest).write_bytes(result.data["content"])
        except OSError as error:
            self.io.print_output(str(error))
            return
        self.io.print_output(f"Saved {result.data['fileName']} to {dest}.")

    def _share_meetings(self, token: str) -> None:
        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to share.")
            return
        show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token}))
        share_scope = self.io.prompt_choice(
            [
                "Share All Scheduled Meetings",
                "Share a Single Meeting",
                "Cancel",
            ]
        )
        if share_scope == 3:
            self.io.print_output("Share cancelled.")
            return
        if share_scope == 2:
            meeting_id = self._prompt_meeting_id(meetings, "Meeting ID")
            if meeting_id is None:
                self.io.print_output("Share cancelled.")
                return
        else:
            meeting_id = None
        recipient = self.io.prompt_until_valid(
            "Recipient Email (or press Enter to cancel)",
            requireDeliverableEmail,
            allow_empty=True,
        )
        if not recipient:
            self.io.print_output("Share cancelled.")
            return
        if share_scope == 1:
            show_result(
                self.io,
                self.meeting_controller.handleShareAllMeetings({"token": token, "email": recipient}),
                "Meetings shared.",
            )
        else:
            show_result(
                self.io,
                self.meeting_controller.handleShareMeeting(
                    {"token": token, "meetingId": meeting_id, "email": recipient}
                ),
                "Meeting shared.",
            )

    def _set_reminder(self, token: str) -> None:
        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to set a reminder for.")
            return
        if not show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token})):
            return
        meeting_id = self._prompt_meeting_id(meetings, "Meeting ID")
        if meeting_id is None:
            self.io.print_output("Reminder setup cancelled.")
            return
        remind_at = self.io.prompt_optional_date_time("Reminder Date & Time")
        if remind_at is None:
            self.io.print_output("Reminder setup cancelled.")
            return
        show_result(
            self.io,
            self.meeting_controller.handleSetReminder(
                {"token": token, "meetingId": meeting_id, "sendAt": remind_at}
            ),
            "Reminder set.",
        )

    def _handle_report_conflict_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to report a conflict for.")
            return

        show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token}))
        meeting_id = self._prompt_meeting_id(meetings, "Meeting ID with conflict")
        if meeting_id is None:
            self.io.print_output("Conflict report cancelled.")
            return

        reason = self.io.prompt_until_valid(
            "Conflict Reason / Message (or press Enter to cancel)",
            requireConflictReason,
            allow_empty=True,
        )
        if reason is None:
            self.io.print_output("Conflict report cancelled.")
            return
        show_result(
            self.io,
            self.group_controller.handleReportConflict(
                {"token": token, "meetingId": meeting_id, "reason": reason}
            ),
            "Conflict reported.",
        )

    def _handle_cancel_meeting_flow(self, token: str) -> None:
        group_id = self._ensure_active_group(token, self.group_controller)
        if group_id is None:
            return

        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to cancel.")
            return

        show_result(self.io, self.meeting_controller.handleGetMyMeetings({"token": token}))
        meeting_id = self._prompt_meeting_id(meetings, "Meeting ID to cancel")
        if meeting_id is None:
            self.io.print_output("Meeting cancellation aborted.")
            return
        target_meeting = next(meeting for meeting in meetings if meeting.meetingId == meeting_id)

        when = target_meeting.meetingName
        if target_meeting.scheduledSlots:
            slot = target_meeting.scheduledSlots[0]
            when = f"{when} ({slot.startTime} to {slot.endTime})"
        self.io.print_output(f"WARNING: You are about to cancel Meeting [ID: {target_meeting.meetingId}] {when}.")
        confirm = self.io.prompt_choice(
            [
                "Yes, cancel this meeting",
                "No, keep meeting",
            ]
        )
        if confirm != 1:
            self.io.print_output("Meeting cancellation aborted.")
            return

        show_result(
            self.io,
            self.group_controller.handleCancelMeeting({"token": token, "meetingId": meeting_id}),
            "Meeting cancelled.",
        )
