# Reads .ics calendar files into time slots.

from __future__ import annotations

import re
from datetime import datetime, timedelta

from scheduler.domain.calendar_parser import CalendarParser
from scheduler.domain.time_slot import TimeSlot


class IcsParser(CalendarParser):
    # P1W, P1DT2H, PT1H15M, and the same forms with a leading + or -.
    _DURATION = re.compile(
        r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$"
    )
    # Join any line that starts with a space or tab onto the line before it
    def _unfold(self, fileBytes: bytes) -> list[str]:
        lines = []
        for line in fileBytes.decode("utf-8").splitlines():
            if line[:1] in (" ", "\t") and lines:
                lines[-1] += line[1:]
            else:
                lines.append(line)
        return lines

    # True only if it looks like a calendar with at least one event
    def validateFormat(self, fileBytes: bytes) -> bool:
        text = "\n".join(self._unfold(fileBytes))
        return (
            "BEGIN:VCALENDAR" in text
            and "BEGIN:VEVENT" in text
            and "END:VEVENT" in text
        )

    # Turn 20260301T090000Z or 20260301T090000 into a datetime (the Z is dropped).
    # Returns None if the value is not in that format, such as an all-day date like 20261103.
    def _toDatetime(self, value: str):
        try:
            return datetime.strptime(value.strip().rstrip("Z"), "%Y%m%dT%H%M%S")
        except ValueError:
            return None

    def endTimeDate(self, value: str): #specifically for end time, since it can be in a different format than start time
        try:
            return datetime.strptime(value.strip().rstrip("Z"), "%Y%m%d")
        except ValueError:
            return None

    #test
    def _lastOccurrenceEnd( self, start: datetime, duration: timedelta, rule: str) -> datetime | None:
        ruleParts = dict(
            field.split("=", 1)
            for field in rule.split(";")
            if "=" in field
        )
        if ruleParts.get("FREQ") != "WEEKLY":
            return None

        rawUntil = ruleParts.get("UNTIL")
        parsedUntil = self.endTimeDate(rawUntil) if rawUntil else None
        weekdays = {"MO": 0, "TU": 1, "WE": 2, "TH": 3,
                    "FR": 4, "SA": 5, "SU": 6}
        byDays = {
            weekdays[day]
            for day in ruleParts.get("BYDAY", "").split(",")
            if day in weekdays
        }

        if parsedUntil is None or not byDays:
            return None

        lastDate = parsedUntil.date()
        while lastDate >= start.date() and lastDate.weekday() not in byDays:
            lastDate -= timedelta(days=1)

        if lastDate < start.date():
            return None

        return datetime.combine(lastDate, start.time()) + duration
    
    # Turn PT1H15M, P1D, or P1W into a length. Zero, negative, and junk return None.
    def _toDuration(self, value: str) -> timedelta | None:
        match = self._DURATION.match(value.strip())
        if match is None:
            return None
        sign, weeks, days, hours, minutes, seconds = match.groups()
        if not any((weeks, days, hours, minutes, seconds)):
            return None
        length = timedelta(
            weeks=int(weeks or 0),
            days=int(days or 0),
            hours=int(hours or 0),
            minutes=int(minutes or 0),
            seconds=int(seconds or 0),
        )
        if sign == "-":
            length = -length
        if length.total_seconds() <= 0:
            return None
        return length

    # Make one TimeSlot for each event that has a start and an end
    def parseToSlots(self, fileBytes: bytes) -> list[TimeSlot]:
        slots = []
        start = end = duration = None
        for line in self._unfold(fileBytes):
            if line.startswith("BEGIN:VEVENT"):
                start = end = duration = None
            elif line.startswith("DTSTART"):
                start = self._toDatetime(line.split(":", 1)[1])
            elif line.startswith("RRULE:"): 
                fields = line.split(":", 1)[1].split(";")
                untilValue = next((field.partition("=")[2] for field in fields if field.startswith("UNTIL=")), None)
                if untilValue is not None:
                    end = self._lastOccurrenceEnd(start, duration, line.split(":", 1)[1])
            elif line.startswith("DURATION"):
                duration = self._toDuration(line.split(":", 1)[1])
            elif line.startswith("END:VEVENT"):
                # DTEND wins. A DURATION such as PT1H15M supplies the end when DTEND is absent.
                if start and end is None and duration is not None:
                    end = start + duration
                if start and end:
                    slots.append(TimeSlot(start, end, "once"))
        if not slots:
            raise ValueError("The calendar has no events with a start and end time")
        return slots