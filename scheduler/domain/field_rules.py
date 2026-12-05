"""Checks for one value.

A rule looks at a single value. It does not read the database and it does not
need the other fields on a form. Services call these when they save, so a
caller that skips the CLI cannot skip the rule. The CLI calls the same
function as soon as the value is typed and asks again for that field only.

A check that needs stored data, such as a duplicate email or a reset token,
stays on the service. That method takes only the field it needs, and the CLI
calls it through the controller before asking for the rest of the form.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, time

MAX_GROUP_FILE_BYTES = 20 * 1024 * 1024
GROUP_FILE_EXTENSIONS = {".txt", ".pdf", ".docx"}
MAX_PROFILE_DESCRIPTION_LENGTH = 250


def normalizeIlstuEmail(email: str) -> str:
    """Return the lower-case @ilstu.edu address."""
    email = (email or "").strip().lower()
    local, _, domain = email.partition("@")
    if not local or "." not in domain:
        raise ValueError("A valid email address is required")
    if domain != "ilstu.edu":
        raise ValueError("Email must end with @ilstu.edu")
    return email


def normalizeInviteEmail(email: str) -> str:
    """Return the lower-case address an invitation can be sent to."""
    email = (email or "").strip().lower()
    local, _, domain = email.partition("@")
    if not local or domain != "ilstu.edu":
        raise ValueError("Invitations must go to an @ilstu.edu address")
    return email


def requireDeliverableEmail(email: str) -> str:
    """Return email when it can be used as a recipient."""
    local, at, domain = (email or "").partition("@")
    if not local or not at or "." not in domain:
        raise ValueError("A valid email address is required")
    return email


def requirePassword(password: str) -> str:
    """Return password when it meets the account rule."""
    password = password or ""
    if (
        len(password) < 8
        or not any(character.isalpha() for character in password)
        or not any(character.isdigit() for character in password)
    ):
        raise ValueError("Password must be at least 8 characters and include a letter and a digit")
    return password


def requirePersonName(name: str, label: str) -> str:
    """Return the name without surrounding spaces."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError(f"{label} is required")
    return cleaned


def requireGroupName(groupName: str) -> str:
    """Return the group name without surrounding spaces."""
    if not groupName or not groupName.strip():
        raise ValueError("groupName is required")
    return groupName.strip()


def requireWindowEnd(windowStart, windowEnd) -> None:
    """Reject a search window that ends before it starts."""
    if windowEnd <= windowStart:
        raise ValueError("windowEnd must be after windowStart")


def requirePositiveCount(value: int) -> None:
    """Reject a duration, step, or suggestion cap that is not positive."""
    if value <= 0:
        raise ValueError("durationMinutes, stepMinutes and maxSuggestions must be positive")


def requireCadence(cadence: str) -> str:
    """Return cadence as once, daily, or weekly."""
    cadence = (cadence or "").strip().lower()
    if cadence not in ("once", "daily", "weekly"):
        raise ValueError("cadence must be once, daily, or weekly")
    return cadence


def requireEndAfterStart(startTime, endTime) -> None:
    """Reject a slot whose end is not after its start."""
    if endTime <= startTime:
        raise ValueError("endTime must be after startTime")


def requireDate(raw: str) -> date:
    """Return the date parsed from YYYY-MM-DD."""
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Invalid format. Please use YYYY-MM-DD.") from None


def requireTime(raw: str) -> time:
    """Return the time parsed from HH:MM (24-hour)."""
    try:
        return datetime.strptime(raw, "%H:%M").time()
    except ValueError:
        raise ValueError("Invalid format. Please use HH:MM (24-hour).") from None


_WEEKDAY_CODES = {"M": 0, "TU": 1, "W": 2, "TH": 3, "F": 4, "SA": 5, "SU": 6}


def requireWeekdays(raw: str) -> list[int]:
    """Return the sorted weekday numbers (0=Monday) named by codes like Tu/Th."""
    codes = [part.strip().upper() for part in re.split(r"[/,]", raw or "") if part.strip()]
    if not codes:
        raise ValueError("At least one day of the week is required (e.g. Tu/Th)")
    unknown = [code for code in codes if code not in _WEEKDAY_CODES]
    if unknown:
        raise ValueError("Days must use M/Tu/W/Th/F/Sa/Su (e.g. Tu/Th)")
    return sorted({_WEEKDAY_CODES[code] for code in codes})


def requireLastHeldOnOrAfterFirstHeld(firstHeld: date, lastHeld: date) -> None:
    """Reject a last-held date earlier than the first-held date."""
    if lastHeld < firstHeld:
        raise ValueError("Last held date cannot be before first held date")


def requireReminderMessage(message: str) -> str:
    """Return message when it contains something other than spaces."""
    if not message or not message.strip():
        raise ValueError("Reminder message is required")
    return message


def requireConflictReason(reason: str) -> str:
    """Return reason when it contains something other than spaces."""
    if not reason or not reason.strip():
        raise ValueError("A reason is required")
    return reason


def requireGroupFileExtension(fileName: str) -> str:
    """Return fileName when its extension is one the group can store."""
    extension = os.path.splitext(os.path.basename(fileName or ""))[1].lower()
    if extension not in GROUP_FILE_EXTENSIONS:
        raise ValueError("Group files must be .txt, .pdf, or .docx")
    return fileName


def requireGroupFileSize(size: int) -> None:
    """Reject a file larger than 20 MiB."""
    if size > MAX_GROUP_FILE_BYTES:
        raise ValueError("Files must be 20 MiB or smaller")


def validateProfileDescription(description: str) -> str:
    """Return description when it does not exceed the character limit. Empty descriptions are allowed."""
    if not description or not description.strip():
        return ""
    if len(description.strip()) > MAX_PROFILE_DESCRIPTION_LENGTH:
        raise ValueError(f"Profile description cannot exceed {MAX_PROFILE_DESCRIPTION_LENGTH} characters")
    return description.strip()
