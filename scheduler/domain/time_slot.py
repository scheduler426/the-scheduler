"""One time interval, either a single occurrence or a daily or weekly pattern.

MeetingGenerator asks TimeSlot whether a candidate overlaps someone's
blocked time. overlaps, covers, and occursAt answer that. A slot does not
know which user or meeting it belongs to.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from scheduler.domain.field_rules import requireEndAfterStart


class TimeSlot:
    """A start, an end, and a cadence of once, daily, or weekly.

    A recurring slot must be shorter than one period. Repeats are counted
    from this slot's own start. Optional group metadata preserves the source
    event for expanded one-time occurrences; overlap behavior ignores it.
    """
    ONCE = "once"
    DAILY = "daily"
    WEEKLY = "weekly"
    _PERIODS = {DAILY: timedelta(days=1), WEEKLY: timedelta(weeks=1)}
    _REFERENCE = datetime(2000, 1, 3)

    def __init__(
        self,
        startTime: datetime,
        endTime: datetime,
        cadence: str = ONCE,
        groupId: str | None = None,
        groupCadence: str | None = None,
        repeatUntil: date | None = None,
    ):
        if isinstance(groupId, (date, datetime)):
            if repeatUntil is not None:
                raise ValueError("Repeat through date was provided more than once")
            repeatUntil = groupId
            groupId = None
        if isinstance(repeatUntil, datetime):
            repeatUntil = repeatUntil.date()
        if repeatUntil is not None and not isinstance(repeatUntil, date):
            raise ValueError("Repeat through date must be a date")
        requireEndAfterStart(startTime, endTime)
        if cadence != self.ONCE and cadence not in self._PERIODS:
            raise ValueError(f"Unsupported cadence: {cadence}")
        if cadence in self._PERIODS and endTime - startTime > self._PERIODS[cadence]:
            raise ValueError("A recurring slot cannot be longer than its cadence period")
        if groupId is not None and (not isinstance(groupId, str) or not groupId.strip()):
            raise ValueError("A group identifier must be a non-empty string")
        if groupCadence is not None and groupCadence not in (self.ONCE, *self._PERIODS):
            raise ValueError(f"Unsupported group cadence: {groupCadence}")
        if groupCadence is not None and groupId is None:
            raise ValueError("A group cadence requires a group identifier")
        if groupId is not None and groupCadence is None:
            raise ValueError("A group identifier requires a group cadence")
        if repeatUntil is not None and (cadence == self.ONCE or repeatUntil < startTime.date()):
            raise ValueError("Repeat through date must be on or after a recurring slot's start date")
        self.startTime = startTime
        self.endTime = endTime
        self._cadence = cadence
        self.groupId = groupId
        self.groupCadence = groupCadence
        self.repeatUntil = repeatUntil

    @property
    def cadence(self) -> str:
        return self._cadence

    @property
    def lastOccurrenceDate(self) -> date | None:
        """Return the final scheduled date, or None when a recurring slot is ongoing."""
        if not self._isRecurring():
            return self.startTime.date()
        if self.repeatUntil is None:
            return None
        periodDays = self._PERIODS[self._cadence].days
        elapsedDays = (self.repeatUntil - self.startTime.date()).days
        return self.startTime.date() + timedelta(days=(elapsedDays // periodDays) * periodDays)

    def getDuration(self) -> int:
        """Return the length of one occurrence in seconds."""
        return int((self.endTime - self.startTime).total_seconds())

    def overlaps(self, other: TimeSlot) -> bool:
        """True when this slot and other share any time, including later repeats."""
        if self._isRecurring() and other._isRecurring():
            if self.repeatUntil is not None or other.repeatUntil is not None:
                finite = self if self.repeatUntil is not None else other
                remaining = other if finite is self else self
                lastStart = datetime.combine(finite.repeatUntil, time.max)
                return any(remaining.overlaps(occurrence) for occurrence in finite._occurrencesWithin(finite.startTime, lastStart))
            return self._patternsOverlap(other)
        if self._isRecurring():
            return other.overlaps(self)
        return any(
            self._intervalOverlaps(occurrence)
            for occurrence in other._occurrencesWithin(self.startTime, self.endTime)
        )

    def occursAt(self, dateTime: datetime) -> bool:
        """True when dateTime falls inside an occurrence. The end instant is excluded."""
        return any(
            occurrence.startTime <= dateTime < occurrence.endTime
            for occurrence in self._occurrencesWithin(dateTime, dateTime)
        )

    def covers(self, other: TimeSlot) -> bool:
        """True when one occurrence of this slot contains other from start to end."""
        return any(
            occurrence.startTime <= other.startTime and other.endTime <= occurrence.endTime
            for occurrence in self._occurrencesWithin(other.startTime, other.endTime)
        )

    def _isRecurring(self) -> bool:
        return self._cadence != self.ONCE

    def _occurrencesWithin(self, rangeStart: datetime, rangeEnd: datetime) -> list[TimeSlot]:
        if not self._isRecurring():
            return [self]
        if rangeEnd < self.startTime:
            return []
        period = self._PERIODS[self._cadence]
        duration = self.endTime - self.startTime
        skipped = max(0, (rangeStart - duration - self.startTime) // period)
        current = self.startTime + period * skipped
        occurrences = []
        while current <= rangeEnd:
            if self.repeatUntil is not None and current.date() > self.repeatUntil:
                break
            occurrences.append(TimeSlot(current, current + duration))
            current += period
        return occurrences

    def _intervalOverlaps(self, other: TimeSlot) -> bool:
        return self.startTime < other.endTime and other.startTime < self.endTime

    def _patternsOverlap(self, other: TimeSlot) -> bool:
        bothWeekly = self._cadence == other._cadence == self.WEEKLY
        period = self._PERIODS[self.WEEKLY if bothWeekly else self.DAILY]
        selfOffset = (self.startTime - self._REFERENCE) % period
        otherOffset = (other.startTime - self._REFERENCE) % period
        selfLength = self.endTime - self.startTime
        otherLength = other.endTime - other.startTime
        return any(
            selfOffset < otherOffset + shift + otherLength and otherOffset + shift < selfOffset + selfLength
            for shift in (-period, timedelta(0), period)
        )
