"""Aggregates the occupied/blocked time intervals for all group members within a
target date range, subtracts those busy intervals from the scheduling window, and
computes the intersecting open time slots that fit the requested meeting duration.

MeetingSuggestionService supplies constraints and the group's schedules,
then saves the MeetingPoll this generator builds. The generator does not
read DuckDB. It asks TimeSlot.overlaps rather than reimplementing it.
With no close time, the poll closes in two days.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Iterable, Iterator, Optional

from scheduler.domain.field_rules import requireCadence, requirePositiveCount, requireWindowEnd
from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.time_slot import TimeSlot


class MeetingGenerator:
    """Turns a search window into a few non-overlapping suggestions.

    A candidate counts only when every schedule is free of it, i.e. no
    member has a blocked slot overlapping it. A candidate that overlaps a
    slot already chosen is dropped. createMeetingPoll numbers the
    remaining slots from 1.
    """
    DEFAULT_POLL_DURATION = timedelta(days=2)

    def __init__(self):
        self._suggestedMeetings: list[TimeSlot] = []
        self._constraints: Optional[dict] = None

    def resetMeetingSuggestions(self) -> None:
        """Drop suggestions held on this generator. A saved poll is left as it is."""
        self._suggestedMeetings = []

    def setMeetingConstraints(
        self,
        windowStart: datetime | None = None,
        windowEnd: datetime | None = None,
        durationMinutes: int = 60,
        stepMinutes: int = 30,
        maxSuggestions: int = 5,
        pollClosesAt: Optional[datetime] = None,
        cadence: str = "weekly", 
        searchStartDate: date | None = None,
        searchEndDate: date | None = None,
        dailyStartTime: time = time(9),
        dailyEndTime: time = time(22),
    ) -> None:
        """Remember either a legacy continuous window or dates with daily hours."""
        requirePositiveCount(durationMinutes)
        requirePositiveCount(stepMinutes)
        requirePositiveCount(maxSuggestions)
        cadence = requireCadence(cadence)
        if searchStartDate is not None or searchEndDate is not None:
            if type(searchStartDate) is not date or type(searchEndDate) is not date:
                raise ValueError("Search start and end dates are required")
            if searchEndDate < searchStartDate:
                raise ValueError("Search end date must be on or after start date")
            if type(dailyStartTime) is not time or type(dailyEndTime) is not time or dailyEndTime <= dailyStartTime:
                raise ValueError("Daily end time must be after daily start time")
            if timedelta(minutes=durationMinutes) > datetime.combine(searchStartDate, dailyEndTime) - datetime.combine(searchStartDate, dailyStartTime):
                raise ValueError("Meeting length must fit within the daily hours")
        else:
            requireWindowEnd(windowStart, windowEnd)
        self._constraints = {
            "windowStart": windowStart,
            "windowEnd": windowEnd,
            "duration": timedelta(minutes=durationMinutes),
            "step": timedelta(minutes=stepMinutes),
            "maxSuggestions": maxSuggestions,
            "pollClosesAt": pollClosesAt,
            "cadence": cadence,
            "searchStartDate": searchStartDate,
            "searchEndDate": searchEndDate,
            "dailyStartTime": dailyStartTime,
            "dailyEndTime": dailyEndTime,
            "repeatUntil": searchEndDate if searchStartDate is not None and cadence != "once" else None,
        }

    def generateMeetingSuggestions(self, availabilitySchedules: Iterable[AvailabilitySchedule]) -> list[TimeSlot]:
        """Return the chosen slots, best coverage first, and remember them on this generator."""
        if self._constraints is None:
            raise ValueError("Meeting constraints must be set before generating suggestions")
        schedules = list(availabilitySchedules)
        scored = []
        for candidate in self._candidateSlots():
            score = sum(1 for schedule in schedules if self._isFree(schedule, candidate))
            if schedules and score == len(schedules):
                scored.append((score, candidate))
        scored.sort(key=lambda entry: (-entry[0], entry[1].startTime))
        if self._constraints["searchStartDate"] is not None:
            byDate: dict[date, list[TimeSlot]] = {}
            for _, candidate in scored:
                byDate.setdefault(candidate.startTime.date(), []).append(candidate)
            ordered = (
                candidates[index]
                for index in range(max((len(candidates) for candidates in byDate.values()), default=0))
                for candidates in byDate.values()
                if index < len(candidates)
            )
        else:
            ordered = (candidate for _, candidate in scored)
        chosen: list[TimeSlot] = []
        for candidate in ordered:
            if len(chosen) == self._constraints["maxSuggestions"]:
                break
            if not any(candidate.overlaps(existing) for existing in chosen):
                chosen.append(candidate)
        self._suggestedMeetings = chosen
        return list(chosen)

    def createMeetingPoll(self, slots: Iterable[TimeSlot], groupId: int) -> MeetingPoll:
        """Build an active poll for groupId. It closes in two days when no close time was set."""
        closesAt = self._constraints["pollClosesAt"] if self._constraints else None
        suggestions = {suggestionId: slot for suggestionId, slot in enumerate(slots, start=1)}
        return MeetingPoll(None, groupId, closesAt or datetime.now() + self.DEFAULT_POLL_DURATION, True, suggestions)

    def _candidateSlots(self) -> Iterator[TimeSlot]:
        if self._constraints["searchStartDate"] is not None:
            day = self._constraints["searchStartDate"]
            lastDay = self._constraints["searchEndDate"]
            if self._constraints["cadence"] == "daily":
                lastDay = day
            elif self._constraints["cadence"] == "weekly":
                lastDay = min(lastDay, day + timedelta(days=6))
            duration = self._constraints["duration"]
            while day <= lastDay:
                current = datetime.combine(day, self._constraints["dailyStartTime"])
                dailyEnd = datetime.combine(day, self._constraints["dailyEndTime"])
                while current + duration <= dailyEnd:
                    yield TimeSlot(current, current + duration, self._constraints["cadence"], self._constraints["repeatUntil"])
                    current += self._constraints["step"]
                day += timedelta(days=1)
            return
        current = self._constraints["windowStart"]
        duration = self._constraints["duration"]
        cadence = self._constraints["cadence"]
        while current + duration <= self._constraints["windowEnd"]:
            yield TimeSlot(current, current + duration, cadence)
            current += self._constraints["step"]

    @staticmethod
    def _isFree(schedule: AvailabilitySchedule, candidate: TimeSlot) -> bool:
        """True when none of schedule's blocked slots overlap candidate."""
        return not any(slot.overlaps(candidate) for slot in schedule.retrieveAvailabilitySchedule())
