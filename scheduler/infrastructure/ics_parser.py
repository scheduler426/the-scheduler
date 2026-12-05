# Reads .ics calendar files into time slots.

from __future__ import annotations

import hashlib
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

    def endTimeDate(self, value: str):
        try:
            return datetime.strptime(value.strip().rstrip("Z"), "%Y%m%d")
        except ValueError:
            return None

    def _expandWeeklyOccurrences(
        self, start: datetime, duration: timedelta, rule: str, groupId: str
    ) -> list[TimeSlot] | None:
        ruleParts = dict(
            field.split("=", 1)
            for field in rule.split(";")
            if "=" in field
        )
        if ruleParts.get("FREQ") != "WEEKLY" or ruleParts.get("INTERVAL", "1") != "1":
            return None

        rawUntil = ruleParts.get("UNTIL")
        parsedUntil = self.endTimeDate(rawUntil) if rawUntil else None
        weekdays = {
            "MO": 0,
            "TU": 1,
            "WE": 2,
            "TH": 3,
            "FR": 4,
            "SA": 5,
            "SU": 6,
        }
        byDayNames = ruleParts.get("BYDAY", "").split(",")
        if parsedUntil is None or not byDayNames or any(day not in weekdays for day in byDayNames):
            return None

        byDays = {weekdays[day] for day in byDayNames}
        occurrenceDate = start.date()
        untilDate = parsedUntil.date()
        slots = []
        while occurrenceDate <= untilDate:
            if occurrenceDate.weekday() in byDays:
                occurrenceStart = datetime.combine(occurrenceDate, start.time())
                slots.append(
                    TimeSlot(
                        occurrenceStart,
                        occurrenceStart + duration,
                        TimeSlot.ONCE,
                        groupId,
                        TimeSlot.WEEKLY,
                    )
                )
            occurrenceDate += timedelta(days=1)
        return slots

    @staticmethod
    def _eventGroupId(
        eventLines: list[str],
        uid: str | None,
        fallbackOrdinals: dict[str, int],
    ) -> str:
        if uid:
            return f"ics:uid:{uid.strip()}"

        stableLines = []
        volatileProperties = {"DTSTAMP", "LAST-MODIFIED", "SEQUENCE"}
        for line in eventLines:
            if line in ("BEGIN:VEVENT", "END:VEVENT"):
                continue
            propertyName = line.split(":", 1)[0].split(";", 1)[0].upper()
            if propertyName not in volatileProperties:
                stableLines.append(line.strip())
        canonicalEvent = "\n".join(sorted(stableLines))
        fingerprint = hashlib.sha256(canonicalEvent.encode("utf-8")).hexdigest()
        ordinal = fallbackOrdinals.get(fingerprint, 0) + 1
        fallbackOrdinals[fingerprint] = ordinal
        return f"ics:sha256:{fingerprint}:{ordinal}"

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

    # Make one one-time slot for each event occurrence. Events with neither a DTEND
    # nor a DURATION, and that are not a supported recurrence, are recorded in
    # importWarnings instead of being silently dropped.
    def parseToSlots(self, fileBytes: bytes) -> list[TimeSlot]:
        self.importWarnings: list[str] = []
        slots = []
        start = end = duration = recurrenceRule = summary = uid = None
        eventLines: list[str] = []
        fallbackOrdinals: dict[str, int] = {}
        for line in self._unfold(fileBytes):
            if line.startswith("BEGIN:VEVENT"):
                start = end = duration = recurrenceRule = summary = uid = None
                eventLines = [line]
            elif line.startswith("END:VEVENT"):
                eventLines.append(line)
                groupId = self._eventGroupId(eventLines, uid, fallbackOrdinals)
                eventLines = []
                if start is None:
                    continue
                eventDuration = end - start if end is not None else duration
                if recurrenceRule is not None and eventDuration is not None:
                    recurringSlots = self._expandWeeklyOccurrences(
                        start, eventDuration, recurrenceRule, groupId
                    )
                    if recurringSlots is not None:
                        slots.extend(recurringSlots)
                        continue
                if end is None and duration is not None:
                    end = start + duration
                if end is not None:
                    slots.append(
                        TimeSlot(start, end, TimeSlot.ONCE, groupId, TimeSlot.ONCE)
                    )
                else:
                    label = summary or start.strftime("%Y-%m-%d %H:%M")
                    self.importWarnings.append(
                        f'Skipped event "{label}": it has no end time (no DTEND or DURATION).'
                    )
            else:
                if eventLines:
                    eventLines.append(line)
                propertyName = line.split(":", 1)[0].split(";", 1)[0].upper()
                if propertyName == "DTSTART":
                    start = self._toDatetime(line.split(":", 1)[1])
                elif propertyName == "DTEND":
                    end = self._toDatetime(line.split(":", 1)[1])
                elif propertyName == "DURATION":
                    duration = self._toDuration(line.split(":", 1)[1])
                elif propertyName == "RRULE":
                    recurrenceRule = line.split(":", 1)[1]
                elif propertyName == "SUMMARY":
                    summary = line.split(":", 1)[1] if ":" in line else None
                elif propertyName == "UID":
                    uid = line.split(":", 1)[1]
        if not slots:
            raise ValueError("The calendar has no events with a start and end time")
        return slots
