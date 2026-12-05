from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from scheduler.cli.base_menu import BaseMenu
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.results import show_result
from scheduler.cli.session_state import SessionState
from scheduler.controllers.auth_controller import AuthController
from scheduler.controllers.response import Response
from scheduler.controllers.user_controller import UserController
from scheduler.domain.field_rules import (
    requireDate,
    requireEndAfterStart,
    requireGroupFileSize,
    requireLastHeldOnOrAfterFirstHeld,
    requirePassword,
    requirePersonName,
    requireTime,
    requireWeekdays,
    validateProfileDescription,
    MAX_PROFILE_DESCRIPTION_LENGTH,
)
from scheduler.domain.time_slot import TimeSlot as DomainTimeSlot
from scheduler.services.authentication_service import AuthenticationError

MAX_SCHEDULE_CLUSTER_GAP_DAYS = 14
MIN_SCHEDULE_CLUSTER_OVERLAP_RATIO = 0.5


def clusterEntriesByDateGap(
    entries: list[dict], maxGapDays: int = MAX_SCHEDULE_CLUSTER_GAP_DAYS
) -> list[list[dict]]:
    """Split date-sorted entries into clusters wherever consecutive entries are more than maxGapDays apart.

    This keeps same-time-of-day entries from different terms or years (e.g. a
    recurring Spring 2013 slot and a Spring 2027 slot) from being treated as
    one continuous series.
    """
    sortedEntries = sorted(entries, key=lambda entry: entry["startTime"])
    clusters: list[list[dict]] = []
    for entry in sortedEntries:
        entryDate = entry["startTime"].date()
        if clusters and (entryDate - clusters[-1][-1]["startTime"].date()).days <= maxGapDays:
            clusters[-1].append(entry)
        else:
            clusters.append([entry])
    return clusters


def computeDateRangeOverlapRatio(rangeA: tuple[date, date], rangeB: tuple[date, date]) -> float:
    """Return the overlap between two inclusive date ranges as a fraction of the shorter range's length."""
    overlapStart = max(rangeA[0], rangeB[0])
    overlapEnd = min(rangeA[1], rangeB[1])
    overlapDays = (overlapEnd - overlapStart).days + 1
    if overlapDays <= 0:
        return 0.0
    shorterSpanDays = min((rangeA[1] - rangeA[0]).days, (rangeB[1] - rangeB[0]).days) + 1
    return overlapDays / shorterSpanDays


@dataclass
class TimeSlot:
    slot_id: int
    start_time: datetime
    end_time: datetime
    cadence: str
    group_id: str | None = None
    group_cadence: str | None = None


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
        result = self.user_controller.handleGetProfile({"token": token})
        if not show_result(self.io, result) or not result.data:
            return
        current_data = result.data

        self.io.print_output("Enter new values below, or leave blank (press Enter) to keep existing data.")
        try:
            email_input = self.io.prompt_until_valid(
                f"Email [{current_data['email']}]",
                lambda raw: self.user_controller.checkProfileEmail(token, raw),
                allow_empty=True,
            )
        except AuthenticationError as error:
            self.io.print_output(str(error))
            return
        first_name_input = self.io.prompt_until_valid(
            f"First Name [{current_data['firstName']}]",
            lambda raw: requirePersonName(raw, "First name"),
            allow_empty=True,
        )
        last_name_input = self.io.prompt_until_valid(
            f"Last Name [{current_data['lastName']}]",
            lambda raw: requirePersonName(raw, "Last name"),
            allow_empty=True,
        )

        while True:
            desc_input = self.io.prompt_string(f"Bio / Description (max {MAX_PROFILE_DESCRIPTION_LENGTH} chars, or press Enter to skip) [{current_data['description']}]")
            if not desc_input:
                updated_description = current_data["description"]
                break
            char_count = len(desc_input)
            if char_count > MAX_PROFILE_DESCRIPTION_LENGTH:
                self.io.print_output(f"Description is {char_count} characters (max {MAX_PROFILE_DESCRIPTION_LENGTH}). Please shorten it or press Enter to cancel.")
                continue
            updated_description = desc_input
            break

        updated_email = email_input or current_data["email"]
        updated_first = first_name_input or current_data["firstName"]
        updated_last = last_name_input or current_data["lastName"]

        if not show_result(
            self.io,
            self.user_controller.handleUpdateProfile(
                {
                    "token": token,
                    "email": updated_email,
                    "firstName": updated_first,
                    "lastName": updated_last,
                    "description": updated_description,
                }
            ),
            "Profile updated.",
        ):
            return

        while True:
            current_password = self.io.prompt_password("Current Password (or press Enter to skip)")
            if not current_password:
                self.io.print_output("Password change skipped.")
                return

            verify_result = self.user_controller.verifyPassword({"token": token, "currentPassword": current_password})
            if not show_result(self.io, verify_result):
                if verify_result.status == "forbidden":
                    self.io.print_output("Current password is incorrect.")
                    continue
                return

            new_password = ""
            while True:
                pwd_first = self.io.prompt_until_valid(
                    "New Password (leave blank to skip)",
                    requirePassword,
                    secret=True,
                    allow_empty=True,
                )
                if not pwd_first:
                    self.io.print_output("Password change skipped.")
                    return
                pwd_confirm = self.io.prompt_password("Confirm New Password")
                if pwd_first == pwd_confirm:
                    new_password = pwd_first
                    break
                self.io.print_output("Passwords do not match. Please try again or leave blank to skip.")

            result = self.user_controller.handleChangePassword(
                {"token": token, "currentPassword": current_password, "newPassword": new_password}
            )
            if show_result(self.io, result, "Password updated."):
                return
            if result.status != "forbidden":
                return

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
                self._handle_view_schedule(token)
            elif choice == 2:
                self._handle_manual_edit_schedule(token)
            elif choice == 3:
                self._handle_clear_schedule_flow(token)
            elif choice == 4:
                self._handle_ics_import_flow()
            elif choice == 5:
                return

    def _handle_clear_schedule_flow(self, token: str) -> None:
        self.io.print_output(
            "WARNING: Clearing your availability schedule is permanent.\n"
            "All of your saved time slots will be erased."
        )
        confirm = self.io.prompt_choice(
            [
                "Yes, permanently clear my availability schedule",
                "Cancel",
            ]
        )
        if confirm != 1:
            self.io.print_output("Schedule clear cancelled.")
            return

        show_result(
            self.io,
            self.user_controller.handleUpdateSchedule({"token": token, "slots": []}),
            "Schedule cleared.",
        )
    def _handle_view_schedule(self, token: str) -> None:
        result = self.user_controller.handleGetSchedule({"token": token})
        if result.status != Response.OK:
            show_result(self.io, result)
            return

        slots = result.data["slots"]
        lines = ["=== Availability Schedule ==="]
        if not slots:
            lines.append("(None)")
        else:
            lines.extend(self._format_schedule_slots(slots))
        self.io.print_output("\n".join(lines))

    def _format_schedule_slots(self, slots: list[dict]) -> list[str]:
        return [
            summary
            for _, summary, _ in self._group_schedule_slots(slots)
        ]

    def _group_schedule_slots(
        self, slots: list[dict]
    ) -> list[tuple[datetime, str, list[dict]]]:
        weekday_codes = ("M", "Tu", "W", "Th", "F", "Sa", "Su")
        occurrence_groups: dict[tuple[time, time], list[dict]] = {}
        identified_occurrence_groups: dict[tuple[str, str | None], list[dict]] = {}
        recurring_groups: dict[tuple[str, time, time], list[dict]] = {}

        for slot in slots:
            start = slot["startTime"]
            end = slot["endTime"]
            if slot["cadence"] == "once":
                group_id = slot.get("groupId")
                if group_id is None:
                    key = (start.time(), end.time())
                    occurrence_groups.setdefault(key, []).append(slot)
                else:
                    key = (group_id, slot.get("groupCadence"))
                    identified_occurrence_groups.setdefault(key, []).append(slot)
            else:
                key = (slot["cadence"], start.time(), end.time())
                recurring_groups.setdefault(key, []).append(slot)

        summaries: list[tuple[datetime, str, list[dict]]] = []

        def add_summary(
            cadence: str,
            entries: list[dict],
            last_date: str | None = None,
        ) -> None:
            first = min(entries, key=lambda entry: entry["startTime"])
            start = first["startTime"]
            end = first["endTime"]
            weekdays = sorted({entry["startTime"].weekday() for entry in entries})
            days = (
                "MWF"
                if weekdays == [0, 2, 4]
                else "/".join(weekday_codes[day] for day in weekdays)
            )
            if cadence == "daily" and last_date == "Ongoing":
                days = "Every day"
            last_held = last_date or max(entry["startTime"] for entry in entries).date().isoformat()
            summary = (
                f"Cadence: {cadence} | First held: {start.date().isoformat()} | "
                f"Last held: {last_held} | "
                f"Days: {days} | Time: {start.strftime('%I:%M %p')} - "
                f"{end.strftime('%I:%M %p')}"
            )
            summaries.append((start, summary, entries))

        for entries in occurrence_groups.values():
            for dateCluster in clusterEntriesByDateGap(entries):
                dates = [entry["startTime"].date() for entry in dateCluster]
                first_date, last_date = dates[0], dates[-1]
                if len(dates) > 1 and (last_date - first_date).days == len(dates) - 1:
                    add_summary("daily", dateCluster, last_date.isoformat())
                    continue

                weeks_by_weekday: dict[int, set[tuple[int, int]]] = {}
                for entry in dateCluster:
                    start = entry["startTime"]
                    iso_week = start.isocalendar()
                    weeks_by_weekday.setdefault(start.weekday(), set()).add(
                        (iso_week[0], iso_week[1])
                    )
                repeats_weekly = all(
                    len(weeks) > 1 for weeks in weeks_by_weekday.values()
                )
                if len(dates) > 1 and repeats_weekly:
                    add_summary("weekly", dateCluster, last_date.isoformat())
                    continue

                for entry in dateCluster:
                    add_summary("once", [entry])

        for (_, group_cadence), entries in identified_occurrence_groups.items():
            if group_cadence in ("daily", "weekly"):
                last_date = max(entry["startTime"] for entry in entries).date().isoformat()
                add_summary(group_cadence, entries, last_date)
            else:
                for entry in entries:
                    add_summary("once", [entry])

        for (cadence, _, _), entries in recurring_groups.items():
            for dateCluster in clusterEntriesByDateGap(entries):
                add_summary(cadence, dateCluster, "Ongoing")

        return sorted(summaries, key=lambda item: item[0])

    def _handle_manual_edit_schedule(self, token: str) -> None:
        ok, domain_slots = self._call(lambda: self.user_controller.fetchScheduleSlots(token))
        if not ok:
            return
        slots = [
            TimeSlot(
                index,
                slot.startTime,
                slot.endTime,
                slot.cadence,
                slot.groupId,
                slot.groupCadence,
            )
            for index, slot in enumerate(domain_slots, start=1)
        ]
        original_slots = list(slots)
        while True:
            self.io.print_output("=== Edit Availability Schedule ===")
            schedule_slots = [
                {
                    "startTime": slot.start_time,
                    "endTime": slot.end_time,
                    "cadence": slot.cadence,
                    "groupId": slot.group_id,
                    "groupCadence": slot.group_cadence,
                    "slotIndex": index,
                }
                for index, slot in enumerate(slots)
            ]
            summaries = self._group_schedule_slots(schedule_slots)
            if not slots:
                self.io.print_output("Current Slots: (None)")
            else:
                self.io.print_output(
                    "Current Slots:\n"
                    + "\n".join(f"  {summary}" for _, summary, _ in summaries)
                )

            action = self.io.prompt_choice(
                [
                    "Add Blocked Time Slot",
                    "Remove a Time Slot",
                    "Save Changes",
                    "Cancel Without Saving",
                ]
            )
            if action == 1:
                new_event = self._prompt_new_blocked_slot_occurrences()
                if new_event is None:
                    continue
                occurrences, group_cadence = new_event
                try:
                    validated = [
                        DomainTimeSlot(start, end, "once") for start, end in occurrences
                    ]
                except ValueError as error:
                    self.io.print_output(str(error))
                    continue
                group_id = self._manual_group_id(occurrences, group_cadence)
                next_id = max((slot.slot_id for slot in slots), default=0) + 1
                for domain_slot in validated:
                    slots.append(
                        TimeSlot(
                            next_id,
                            domain_slot.startTime,
                            domain_slot.endTime,
                            domain_slot.cadence,
                            group_id,
                            group_cadence,
                        )
                    )
                    next_id += 1
            elif action == 2:
                if not slots:
                    self.io.print_output("No slots available to remove.")
                    continue
                for idx, (_, summary, _) in enumerate(summaries, start=1):
                    self.io.print_output(f"  [{idx}] {summary}")
                group_num = self.io.prompt_optional_int(
                    f"Enter summary number to remove (1-{len(summaries)})"
                )
                if group_num is None:
                    self.io.print_output("Slot removal cancelled.")
                    continue
                if 1 <= group_num <= len(summaries):
                    _, summary, entries = summaries[group_num - 1]
                    removed_indices = {entry["slotIndex"] for entry in entries}
                    slots = [
                        slot
                        for index, slot in enumerate(slots)
                        if index not in removed_indices
                    ]
                    count = len(removed_indices)
                    occurrence_word = "occurrence" if count == 1 else "occurrences"
                    self.io.print_output(
                        f"Marked {count} saved {occurrence_word} for removal: {summary}. "
                        "Choose Save Changes to apply."
                    )
                else:
                    self.io.print_output("Invalid summary number.")
            elif action == 3:
                any_removed = any(slot not in slots for slot in original_slots)
                if any_removed:
                    payload = [
                        {
                            "startTime": slot.start_time,
                            "endTime": slot.end_time,
                            "cadence": slot.cadence,
                            "groupId": slot.group_id,
                            "groupCadence": slot.group_cadence,
                        }
                        for slot in slots
                    ]
                    result = self.user_controller.handleUpdateSchedule({"token": token, "slots": payload})
                else:
                    added_slots = [slot for slot in slots if slot not in original_slots]
                    payload = [
                        {
                            "startTime": slot.start_time,
                            "endTime": slot.end_time,
                            "cadence": slot.cadence,
                            "groupId": slot.group_id,
                            "groupCadence": slot.group_cadence,
                        }
                        for slot in added_slots
                    ]
                    result = self.user_controller.handleAddScheduleSlots({"token": token, "slots": payload})
                if show_result(self.io, result, "Schedule saved."):
                    return
            elif action == 4:
                self.io.print_output("Schedule changes discarded.")
                return

    def _prompt_new_blocked_slot_occurrences(
        self,
    ) -> tuple[list[tuple[datetime, datetime]], str] | None:
        """Ask for a new blocked event's cadence, then its details. None means cancelled."""
        cadence_idx = self.io.prompt_choice(["Weekly", "Once", "Cancel"])
        if cadence_idx == 3:
            self.io.print_output("Add time slot cancelled.")
            return None
        if cadence_idx == 1:
            occurrences = self._prompt_weekly_blocked_slot()
            group_cadence = "weekly"
        else:
            occurrences = self._prompt_once_blocked_slot()
            group_cadence = "once"
        if occurrences is None:
            return None
        return occurrences, group_cadence

    @staticmethod
    def _manual_group_id(
        occurrences: list[tuple[datetime, datetime]], groupCadence: str
    ) -> str:
        canonicalEvent = "\n".join(
            [groupCadence]
            + sorted(f"{start.isoformat()}|{end.isoformat()}" for start, end in occurrences)
        )
        fingerprint = hashlib.sha256(canonicalEvent.encode("utf-8")).hexdigest()
        return f"manual:sha256:{fingerprint}"

    def _prompt_weekly_blocked_slot(self) -> list[tuple[datetime, datetime]] | None:
        first_held = self.io.prompt_until_valid(
            "First Held Date (YYYY-MM-DD, or press Enter to cancel)",
            requireDate,
            allow_empty=True,
        )
        if first_held is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        last_held = self.io.prompt_until_valid(
            "Last Held Date (YYYY-MM-DD, or press Enter to cancel)",
            lambda raw: self._validate_last_held(raw, first_held),
            allow_empty=True,
        )
        if last_held is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        weekdays = self.io.prompt_until_valid(
            "Days of Week (M/Tu/W/Th/F/Sa/Su, separated by '/'; e.g., Tu/Th; or press Enter to cancel)",
            requireWeekdays,
            allow_empty=True,
        )
        if weekdays is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        start_time = self.io.prompt_until_valid(
            "Start Time (HH:MM, or press Enter to cancel)",
            requireTime,
            allow_empty=True,
        )
        if start_time is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        end_time = self.io.prompt_until_valid(
            "End Time (HH:MM, or press Enter to cancel)",
            lambda raw: self._validate_end_time(raw, start_time),
            allow_empty=True,
        )
        if end_time is None:
            self.io.print_output("Add time slot cancelled.")
            return None

        occurrences = [
            (datetime.combine(current, start_time), datetime.combine(current, end_time))
            for current in self._dates_between(first_held, last_held)
            if current.weekday() in weekdays
        ]
        if not occurrences:
            self.io.print_output(
                "No matching dates between First Held and Last Held for the selected days."
            )
            return None
        return occurrences

    def _prompt_once_blocked_slot(self) -> list[tuple[datetime, datetime]] | None:
        event_date = self.io.prompt_until_valid(
            "Event Date (YYYY-MM-DD, or press Enter to cancel)",
            requireDate,
            allow_empty=True,
        )
        if event_date is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        start_time = self.io.prompt_until_valid(
            "Start Time (HH:MM, or press Enter to cancel)",
            requireTime,
            allow_empty=True,
        )
        if start_time is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        end_time = self.io.prompt_until_valid(
            "End Time (HH:MM, or press Enter to cancel)",
            lambda raw: self._validate_end_time(raw, start_time),
            allow_empty=True,
        )
        if end_time is None:
            self.io.print_output("Add time slot cancelled.")
            return None
        return [(datetime.combine(event_date, start_time), datetime.combine(event_date, end_time))]

    @staticmethod
    def _validate_last_held(raw: str, first_held: date) -> date:
        value = requireDate(raw)
        requireLastHeldOnOrAfterFirstHeld(first_held, value)
        return value

    @staticmethod
    def _validate_end_time(raw: str, start_time: time) -> time:
        value = requireTime(raw)
        requireEndAfterStart(start_time, value)
        return value

    @staticmethod
    def _dates_between(first: date, last: date):
        current = first
        while current <= last:
            yield current
            current += timedelta(days=1)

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

        if show_result(
            self.io,
            self.user_controller.handleDeleteAccount({"token": token, "password": password}),
            "Account deleted.",
        ):
            self.session_state.clear()
            return True
        return False

    def _handle_ics_import_flow(self) -> None:
        token = self.session_state.get_token()
        while self.session_state.is_authenticated():
            file_path = self.io.prompt_string("Path to .ics file (or press Enter to cancel)")
            if not file_path:
                self.io.print_output(".ics import cancelled.")
                return
            if len(file_path) >= 2 and file_path[0] == file_path[-1] and file_path[0] in {"'", '"'}:
                file_path = file_path[1:-1]
            path = Path(file_path)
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
            if show_result(
                self.io,
                self.user_controller.handleUploadIcs(
                    {"token": token, "fileName": path.name, "fileBytes": file_bytes}
                ),
                "Calendar imported.",
            ):
                return
