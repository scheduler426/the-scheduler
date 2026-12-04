"""The times one user has marked as blocked/unavailable.

AvailabilitySchedule holds TimeSlot values. UserService and
AvailabilityScheduleRepository move that list to and from storage.
Overlap checks stay on TimeSlot. This class does not parse a calendar file.
"""

from __future__ import annotations

from typing import Iterable, Optional

from scheduler.domain.time_slot import TimeSlot


class AvailabilitySchedule:
    """In-memory blocked slots for one user id.

    Reading returns a copy. Updating replaces the whole list, and clearing
    empties it. Callers persist the result through the schedule repository.
    """
    def __init__(self, userId: Optional[int], blockedSlots: Optional[Iterable[TimeSlot]] = None):
        self._userId = userId
        self._blockedSlots: list[TimeSlot] = list(blockedSlots or [])

    @property
    def userId(self) -> Optional[int]:
        return self._userId

    def retrieveAvailabilitySchedule(self) -> list[TimeSlot]:
        """Return a copy of the blocked slots."""
        return list(self._blockedSlots)

    def updateAvailabilitySchedule(self, slots: Iterable[TimeSlot]) -> None:
        """Replace every stored slot with slots."""
        self._blockedSlots = list(slots)

    def clearAvailabilitySchedule(self) -> None:
        self._blockedSlots.clear()
