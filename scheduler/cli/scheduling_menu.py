from __future__ import annotations

from datetime import datetime, time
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
    requireConflictReason,
    requireDate,
    requireDeliverableEmail,
    requirePositiveCount,
    requireTime,
)
from scheduler.slot_formatting import format_slot_details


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

        active_name = self.session_state.get_active_group_name()
        name_part = f"{active_name} " if active_name else ""
        active_label = f"{name_part}(ID: {group_id})"
        self.io.print_output(
            f"=== Meeting Polls & Suggestions Menu ===\nActive Group: {active_label}"
        )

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
        start_date = self.io.prompt_until_valid(
            "Search from date (YYYY-MM-DD, Enter to cancel)", requireDate, allow_empty=True
        )
        if start_date is None:
            self.io.print_output("Suggestion generation cancelled.")
            return
        def end_date(raw: str):
            value = requireDate(raw)
            if value < start_date:
                raise ValueError("Search through date cannot be before search from date")
            return value

        end_date_value = self.io.prompt_until_valid(
            "Search through date (YYYY-MM-DD, Enter to cancel)", end_date, allow_empty=True
        )
        if end_date_value is None:
            self.io.print_output("Suggestion generation cancelled.")
            return

        daily_start = self.io.prompt_until_valid(
            "Earliest meeting start each day (HH:MM, Enter for 09:00)", requireTime, allow_empty=True
        ) or time(9)
        def end_time(raw: str):
            value = requireTime(raw)
            if value <= daily_start:
                raise ValueError("Latest meeting end must be after earliest start")
            return value

        while True:
            daily_end = self.io.prompt_until_valid(
                "Latest meeting end each day (HH:MM, Enter for 22:00)", end_time, allow_empty=True
            ) or time(22)
            if daily_end > daily_start:
                break
            self.io.print_output("Latest meeting end must be after earliest start.")

        def meeting_length(value: int) -> None:
            requirePositiveCount(value)
            if value > (datetime.combine(start_date, daily_end) - datetime.combine(start_date, daily_start)).total_seconds() / 60:
                raise ValueError("Meeting length must fit within the daily hours")

        duration = self.io.prompt_optional_int("Meeting length (minutes)", validate=meeting_length)
        if duration is None:
            self.io.print_output("Suggestion generation cancelled.")
            return
        cadence_choice = self.io.prompt_choice(
            ["One-time meeting", "Repeat daily", "Repeat weekly", "Cancel"]
        )
        if cadence_choice == 4:
            self.io.print_output("Suggestion generation cancelled.")
            return
        cadence = {1: "once", 2: "daily", 3: "weekly"}[cadence_choice]
        response = self.scheduling_controller.handleGenerateSuggestions(
            {
                "token": token,
                "groupId": group_id,
                "searchStartDate": start_date,
                "searchEndDate": end_date_value,
                "dailyStartTime": daily_start,
                "dailyEndTime": daily_end,
                "durationMinutes": duration,
                "cadence": cadence,
            }
        )
        if response.status != Response.OK or response.data is None or response.message:
            show_result(self.io, response, "Suggestions generated.")
            return
        self.io.print_output(self._format_generated_poll(response.data))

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
                "\n".join(
                    [
                        f"Option {idx} of {len(slots)}:",
                        *self._format_suggestion(slot),
                    ]
                )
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
        ok, members = self._call(lambda: self.membership_controller.fetchGroupMembers(token, group_id))
        if not ok:
            return
        voted_ids = set(status.get("alreadyVoted", []))
        voted_emails = [member.email for member in members if member.userId in voted_ids]
        pending_emails = [member["email"] for member in status.get("unvotedMembers", [])]
        self.io.print_output(
            f"{self.scheduling_controller.formatPollDetails(active_poll, compactSuggestions=True)}\n\n"
            f"Voted: {', '.join(voted_emails) or 'none'}\n"
            f"Not voted: {', '.join(pending_emails) or 'none'}"
        )
        if not pending_emails:
            return
        follow_choice = self.io.prompt_choice(["Send Email Reminder to Pending Voters", "Back"])
        if follow_choice != 1:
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
        self.io.print_output(
            f"{self.scheduling_controller.formatPollDetails(active_poll, status, compactSuggestions=True)}\n\n"
            f"{self.scheduling_controller.formatTopSuggestions(active_poll)}\n"
        )
        suggestion_id = self.io.prompt_optional_int("Winning Suggestion ID")
        if suggestion_id is None:
            self.io.print_output("Meeting finalization cancelled.")
            return
        response = self.scheduling_controller.handleFinalizeMeeting(
            {"token": token, "groupId": group_id, "suggestionId": suggestion_id}
        )
        if response.status != Response.OK or response.data is None or response.message:
            show_result(self.io, response, "Meeting finalized.")
            return
        self.io.print_output(self._format_finalized_meeting(response.data))

    @staticmethod
    def _format_suggestion(slot: dict, tally=None) -> list[str]:
        lines = [f"  suggestionId: {slot['suggestionId']}", *format_slot_details(slot)]
        if tally is not None:
            lines.append(f"  tally: {tally}")
        return lines

    def _format_generated_poll(self, poll: dict) -> str:
        lines = [
            f"Poll {poll['pollId']} for group {poll['groupId']}",
            f"Closes: {poll['closesAt']:%Y-%m-%d %H:%M}",
            f"Active: {poll['isActive']}",
            "Suggestions:",
        ]
        suggestions = poll.get("suggestions", [])
        if not suggestions:
            lines.append("  (none)")
        for index, slot in enumerate(suggestions):
            if index:
                lines.append("")
            lines.extend(self._format_suggestion(slot))
        return "\n".join(lines)

    @staticmethod
    def _format_scheduled_slots(slots: list[dict]) -> list[str]:
        lines = ["Scheduled Slots:"]
        if not slots:
            lines.append("  (none)")
            return lines
        for index, slot in enumerate(slots):
            if index:
                lines.append("")
            lines.extend(format_slot_details(slot))
        return lines

    def _format_finalized_meeting(self, meeting: dict) -> str:
        lines = [
            f"meetingId: {meeting['meetingId']}",
            f"groupId: {meeting['groupId']}",
            f"meetingName: {meeting['meetingName']}",
            f"status: {meeting['status']}",
            *self._format_scheduled_slots(meeting["scheduledSlots"]),
        ]
        return "\n".join(lines)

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
            self._show_my_meetings(token)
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

    def _show_my_meetings(self, token: str) -> bool:
        response = self.meeting_controller.handleGetMyMeetings({"token": token})
        if response.status != Response.OK:
            return show_result(self.io, response)
        meetings = response.data or []
        if not meetings:
            self.io.print_output("(none)")
            return True

        ok, groups = self._call(lambda: self.group_controller.fetchUserGroups(token))
        group_names = {group.groupId: group.groupName for group in groups} if ok else {}
        displayed = []
        for meeting in meetings:
            lines = [
                f"meetingId: {meeting['meetingId']}",
                f"groupId: {meeting['groupId']}",
                f"groupName: {group_names.get(meeting['groupId'], 'unavailable')}",
                f"status: {meeting['status']}",
                *self._format_scheduled_slots(meeting["scheduledSlots"]),
            ]
            displayed.append("\n".join(lines))
        self.io.print_output("\n\n".join(displayed))
        return True

    def _export_meeting(self, token: str) -> None:
        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to export.")
            return
        if not self._show_my_meetings(token):
            return
        meeting_id = self._prompt_meeting_id(meetings, "Meeting ID")
        if meeting_id is None:
            self.io.print_output("Export cancelled.")
            return
        dest = self.io.prompt_string("Destination folder or .ics file path (or press Enter to cancel)")
        if not dest:
            self.io.print_output("Export cancelled.")
            return
        result = self.meeting_controller.handleExportIcs({"token": token, "meetingId": meeting_id})
        if result.status != Response.OK:
            self.io.print_output(result.message or result.status)
            return
        target = Path(dest)
        if target.is_dir():
            target = target / result.data["fileName"]
        elif target.suffix.lower() != ".ics":
            self.io.print_output("Enter an existing folder or a file path ending in .ics.")
            return
        try:
            target.write_bytes(result.data["content"])
        except OSError as error:
            self.io.print_output(f"Could not save the calendar to {target}: {error}")
            return
        self.io.print_output(f"Saved calendar to {target}.")

    def _share_meetings(self, token: str) -> None:
        ok, meetings = self._call(lambda: self.meeting_controller.fetchUserMeetings(token))
        if not ok:
            return
        if not meetings:
            self.io.print_output("No scheduled meetings found to share.")
            return
        self._show_my_meetings(token)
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
        recipient = self.io.prompt_optional_email("Recipient Email", requireDeliverableEmail)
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
        if not self._show_my_meetings(token):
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

        self._show_my_meetings(token)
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

        self._show_my_meetings(token)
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
