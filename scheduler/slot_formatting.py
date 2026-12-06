"""Shared human-readable formatting for scheduled and suggested time slots."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from scheduler.domain.time_slot import TimeSlot


def format_slot_details(slot: TimeSlot | Mapping[str, Any], prefix: str = "  ") -> list[str]:
    """Render a slot's weekday, times, cadence, and occurrence dates."""
    if not isinstance(slot, TimeSlot):
        slot = TimeSlot(
            slot["startTime"],
            slot["endTime"],
            slot["cadence"],
            repeatUntil=slot.get("repeatUntil"),
        )
    details = [
        f"{prefix}weekday: {slot.startTime:%A}",
        f"{prefix}startTime: {slot.startTime:%H:%M}",
        f"{prefix}endTime: {slot.endTime:%H:%M}",
        f"{prefix}cadence: {slot.cadence}",
    ]
    if slot.cadence == TimeSlot.ONCE:
        details.append(f"{prefix}Date: {slot.startTime.date().isoformat()}")
        return details

    lastOccurrence = slot.lastOccurrenceDate
    details.extend([
        f"{prefix}First occurrence: {slot.startTime.date().isoformat()}",
        f"{prefix}Last occurrence: {lastOccurrence.isoformat() if lastOccurrence else 'Ongoing'}",
    ])
    return details
