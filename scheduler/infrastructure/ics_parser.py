# Reads .ics calendar files into time slots.

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta

from scheduler.domain.calendar_parser import CalendarParser
from scheduler.domain.time_slot import TimeSlot


class IcsParser(CalendarParser):
    """Parse timed events and bounded weekly RRULEs into availability slots."""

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
        for format in ("%Y%m%d", "%Y%m%dT%H%M%S"):
            try:
                return datetime.strptime(value.strip().rstrip("Z"), format)
            except ValueError:
                continue
        return None

    @staticmethod
    def _parseUntil(value: str) -> date | datetime:
        if re.fullmatch(r"\d{8}", value):
            try:
                return datetime.strptime(value, "%Y%m%d").date()
            except ValueError as error:
                raise ValueError("UNTIL must be a valid date or local date-time") from error
        if re.fullmatch(r"\d{8}T\d{6}", value):
            try:
                return datetime.strptime(value, "%Y%m%dT%H%M%S")
            except ValueError as error:
                raise ValueError("UNTIL must be a valid date or local date-time") from error
        raise ValueError("UNTIL must use YYYYMMDD or YYYYMMDDTHHMMSS")

    @staticmethod
    def _parseWeeklyRule(
        start: datetime, rule: str
    ) -> tuple[set[int], int | None, date | datetime | None]:
        supportedParts = {"FREQ", "INTERVAL", "BYDAY", "UNTIL", "COUNT"}
        ruleParts = {}
        for field in rule.split(";"):
            if not field or "=" not in field:
                raise ValueError("RRULE contains a malformed component")
            name, value = field.split("=", 1)
            name = name.upper()
            if not name or not value or name in ruleParts:
                raise ValueError("RRULE contains an empty or duplicate component")
            if name not in supportedParts:
                raise ValueError(f"RRULE component {name} is not supported")
            ruleParts[name] = value

        if ruleParts.get("FREQ") != "WEEKLY":
            raise ValueError("Only weekly RRULE values are supported")
        if ruleParts.get("INTERVAL", "1") != "1":
            raise ValueError("Only weekly INTERVAL=1 is supported")

        rawUntil = ruleParts.get("UNTIL")
        rawCount = ruleParts.get("COUNT")
        if (rawUntil is None) == (rawCount is None):
            raise ValueError("Weekly RRULE must contain exactly one of UNTIL or COUNT")

        until = IcsParser._parseUntil(rawUntil) if rawUntil is not None else None
        count = None
        if rawCount is not None:
            if re.fullmatch(r"[0-9]+", rawCount) is None or int(rawCount) <= 0:
                raise ValueError("COUNT must be a positive integer")
            count = int(rawCount)

        weekdays = {
            "MO": 0,
            "TU": 1,
            "WE": 2,
            "TH": 3,
            "FR": 4,
            "SA": 5,
            "SU": 6,
        }
        byDayNames = ruleParts.get("BYDAY")
        if byDayNames is None:
            byDays = {start.weekday()}
        else:
            names = byDayNames.split(",")
            if any(day not in weekdays for day in names) or len(set(names)) != len(names):
                raise ValueError("BYDAY must contain unique weekday codes from MO through SU")
            byDays = {weekdays[day] for day in names}

        return byDays, count, until

    @staticmethod
    def _parseExdates(values: list[str]) -> set[datetime]:
        excludedStarts = set()
        for value in values:
            for item in value.split(","):
                try:
                    excludedStarts.add(datetime.strptime(item, "%Y%m%dT%H%M%S"))
                except ValueError as error:
                    raise ValueError(
                        "EXDATE values must use YYYYMMDDTHHMMSS"
                    ) from error
        return excludedStarts

    def _expandWeeklyOccurrences(
        self,
        start: datetime,
        duration: timedelta,
        rule: str,
        groupId: str,
        excludedStarts: set[datetime],
    ) -> list[TimeSlot]:
        byDays, count, until = self._parseWeeklyRule(start, rule)
        occurrenceDate = start.date()
        untilDate = until.date() if isinstance(until, datetime) else until
        generatedCount = 0
        slots = []
        while (count is None or generatedCount < count) and (
            untilDate is None or occurrenceDate <= untilDate
        ):
            if occurrenceDate.weekday() in byDays:
                occurrenceStart = datetime.combine(occurrenceDate, start.time())
                if not isinstance(until, datetime) or occurrenceStart <= until:
                    generatedCount += 1
                    if occurrenceStart not in excludedStarts:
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
        # Exact duplicates have no content-based discriminator beyond this parse's ordinal.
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
        start = end = duration = summary = uid = None
        recurrenceRules: list[str] = []
        exdateValues: list[str] = []
        eventLines: list[str] = []
        fallbackOrdinals: dict[str, int] = {}
        for line in self._unfold(fileBytes):
            if line.startswith("BEGIN:VEVENT"):
                start = end = duration = summary = uid = None
                recurrenceRules = []
                exdateValues = []
                eventLines = [line]
            elif line.startswith("END:VEVENT"):
                eventLines.append(line)
                groupId = self._eventGroupId(eventLines, uid, fallbackOrdinals)
                eventLines = []
                if start is None:
                    continue
                label = summary or start.strftime("%Y-%m-%d %H:%M")
                if len(recurrenceRules) > 1:
                    self.importWarnings.append(
                        f'Skipped event "{label}": multiple RRULE values are not supported.'
                    )
                    continue
                recurrenceRule = recurrenceRules[0] if recurrenceRules else None
                try:
                    excludedStarts = self._parseExdates(exdateValues)
                except ValueError as error:
                    self.importWarnings.append(f'Skipped event "{label}": {error}.')
                    continue

                eventDuration = end - start if end is not None else duration
                if recurrenceRule is not None:
                    if eventDuration is None:
                        try:
                            self._parseWeeklyRule(start, recurrenceRule)
                        except ValueError as error:
                            self.importWarnings.append(
                                f'Skipped event "{label}": {error}.'
                            )
                            continue
                        self.importWarnings.append(
                            f'Skipped event "{label}": it has no end time (no DTEND or DURATION).'
                        )
                        continue
                    try:
                        slots.extend(
                            self._expandWeeklyOccurrences(
                                start,
                                eventDuration,
                                recurrenceRule,
                                groupId,
                                excludedStarts,
                            )
                        )
                    except ValueError as error:
                        self.importWarnings.append(
                            f'Skipped event "{label}": {error}.'
                        )
                    continue
                if end is None and duration is not None:
                    end = start + duration
                if end is not None and start not in excludedStarts:
                    slots.append(
                        TimeSlot(start, end, TimeSlot.ONCE, groupId, TimeSlot.ONCE)
                    )
                elif end is None:
                    self.importWarnings.append(
                        f'Skipped event "{label}": it has no end time (no DTEND or DURATION).'
                    )
            else:
                if eventLines:
                    eventLines.append(line)
                propertyHeader, separator, value = line.partition(":")
                propertyName = propertyHeader.split(";", 1)[0].upper()
                if propertyName == "DTSTART":
                    start = self._toDatetime(value) if separator else None
                elif propertyName == "DTEND":
                    end = self._toDatetime(value) if separator else None
                elif propertyName == "DURATION":
                    duration = self._toDuration(value) if separator else None
                elif propertyName == "RRULE":
                    recurrenceRules.append(value if separator else "")
                elif propertyName == "EXDATE":
                    if not separator:
                        exdateValues.append("")
                    else:
                        exdateValues.append(value)
                elif propertyName == "SUMMARY":
                    summary = value if separator else None
                elif propertyName == "UID":
                    uid = value if separator else None
        if not slots:
            raise ValueError("The calendar has no events with a start and end time")
        return slots
