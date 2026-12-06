# Entry point for suggestions, votes, and confirming a meeting time.

from __future__ import annotations

from datetime import time

from scheduler.controllers.response import Response, respond
from scheduler.domain.meeting_poll import MeetingPoll
from scheduler.domain.time_slot import TimeSlot
from scheduler.services.authentication_service import AuthenticationService
from scheduler.services.meeting_suggestion_service import MeetingSuggestionService
from scheduler.slot_formatting import format_slot_details


class SchedulingController:
    def __init__(self, suggestionService: MeetingSuggestionService, authService: AuthenticationService):
        self._suggestionService = suggestionService
        self._authService = authService

    def handleGenerateSuggestions(self, request: dict) -> Response:
        return respond(lambda: self._generateSuggestions(request))

    def handleResetPoll(self, request: dict) -> Response:
        return respond(lambda: self._resetPoll(request))

    def handleFinalizeMeeting(self, request: dict) -> Response:
        return respond(lambda: self._finalizeMeeting(request))

    def handleCastVote(self, request: dict) -> Response:
        return respond(lambda: self._castVote(request))

    def handleGetPollStatus(self, request: dict) -> Response:
        return respond(lambda: self._getPollStatus(request))

    def handleGetActivePollDetails(self, request: dict) -> Response:
        """Return the open poll, or ok with data None when the group has no open poll."""
        return respond(lambda: self._activePollDetails(request))

    def fetchActivePoll(self, token: str, groupId: int) -> MeetingPoll | None:
        """Return the group's open poll, or None. Raises when the token cannot see the group."""
        session = self._authService.requireSession(token)
        return self._suggestionService.findActivePoll(groupId, session.userId)

    def fetchPollStatus(self, token: str, pollId: int) -> dict:
        """Return one poll's tally and the members who have not voted."""
        session = self._authService.requireSession(token)
        poll = self._suggestionService.getPollById(pollId, session.userId)
        unvoted = self._suggestionService.getUnvotedMembers(poll.groupId, session.userId)
        return self._statusData(poll, unvoted)

    def formatPollDetails(
        self,
        poll: MeetingPoll,
        status: dict | None = None,
        *,
        compactSuggestions: bool = False,
    ) -> str:
        """Turn a poll into the text a menu can print. status adds who has not voted."""
        lines = [
            f"Poll {poll.pollId} for group {poll.groupId}",
            f"Closes: {poll.closesAt:%Y-%m-%d %H:%M}",
            f"Active: {poll.isActive}",
            "Suggestions:",
        ]
        tally = poll.voteTally
        suggestions = list(poll.suggestions.items())
        if compactSuggestions:
            lines.extend(self._formatCompactSuggestions(suggestions, tally))
        else:
            for index, (suggestionId, slot) in enumerate(suggestions):
                if index:
                    lines.append("")
                lines.extend(self._formatSuggestion(suggestionId, slot))
                lines.append(f"  tally: {tally.get(suggestionId, 0)}")
        if status is not None:
            waiting = ", ".join(member["email"] for member in status.get("unvotedMembers", [])) or "none"
            lines.append(f"Not voted: {waiting}")
        return "\n".join(lines)

    def formatTopSuggestions(self, poll: MeetingPoll) -> str:
        """Format up to three suggestions by tally, retaining poll order for ties."""
        tally = poll.voteTally
        ordered = sorted(
            poll.suggestions.items(),
            key=lambda item: -tally.get(item[0], 0),
        )[:3]
        lines = ["Top 3 suggestions:"]
        if not ordered:
            lines.append("  (none)")
        lines.extend(self._formatCompactSuggestions(ordered, tally))
        return "\n".join(lines)

    @classmethod
    def _formatCompactSuggestions(
        cls,
        suggestions: list[tuple[int, TimeSlot]],
        tally: dict[int, float],
    ) -> list[str]:
        fields = [
            (suggestionId, *cls._compactSuggestionFields(slot), tally.get(suggestionId, 0))
            for suggestionId, slot in suggestions
        ]
        if not fields:
            return []
        widths = [
            max(len(f"suggestionId: {row[0]}") for row in fields),
            max(len(row[1]) for row in fields),
            max(len(row[2]) for row in fields),
            max(len(row[3]) for row in fields),
        ]
        lines = []
        for suggestionId, weekdayTime, cadence, dateRange, score in fields:
            suggestionLabel = f"suggestionId: {suggestionId:>{widths[0] - len('suggestionId: ')}}"
            lines.append(
                f"  {suggestionLabel}; {weekdayTime:<{widths[1]}}; "
                f"{cadence:<{widths[2]}}; {dateRange:<{widths[3]}}; tally: {score}"
            )
        return lines

    @staticmethod
    def _compactSuggestionFields(slot: TimeSlot) -> tuple[str, str, str]:
        weekday = slot.startTime.strftime("%A")
        if slot.cadence == TimeSlot.WEEKLY:
            weekday += "s"
        elif slot.cadence == TimeSlot.DAILY:
            weekday = "Daily"
        lastOccurrence = slot.lastOccurrenceDate
        if slot.cadence == TimeSlot.ONCE:
            dateRange = f"Date: {slot.startTime.date().isoformat()}"
        else:
            dateRange = (
                f"From {slot.startTime.date().isoformat()} to "
                f"{lastOccurrence.isoformat() if lastOccurrence else 'Ongoing'}"
            )
        return (
            f"{weekday}, {slot.startTime:%H:%M} to {slot.endTime:%H:%M}",
            slot.cadence,
            dateRange,
        )

    @staticmethod
    def _formatSuggestion(suggestionId: int, slot: TimeSlot) -> list[str]:
        return [f"  suggestionId: {suggestionId}", *format_slot_details(slot)]

    def _generateSuggestions(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        (groupId,) = self._required(request, "groupId")
        datedWindow = "searchStartDate" in request or "searchEndDate" in request
        constraints = {
            "durationMinutes": request.get("durationMinutes", 60),
            "stepMinutes": request.get("stepMinutes", 30),
            "maxSuggestions": request.get("maxSuggestions", 5),
            "cadence": request.get("cadence", "once" if datedWindow else "weekly"),
        }
        if datedWindow:
            constraints.update({
                "searchStartDate": request.get("searchStartDate"),
                "searchEndDate": request.get("searchEndDate"),
                "dailyStartTime": request.get("dailyStartTime", time(9)),
                "dailyEndTime": request.get("dailyEndTime", time(22)),
            })
        else:
            windowStart, windowEnd = self._required(request, "windowStart", "windowEnd")
            constraints.update({"windowStart": windowStart, "windowEnd": windowEnd})
        if request.get("pollClosesAt") is not None:
            constraints["pollClosesAt"] = request["pollClosesAt"]
        poll = self._suggestionService.generateSuggestions(groupId, constraints, session.userId)
        return self._pollData(poll)

    def _resetPoll(self, request: dict) -> None:
        session = self._authService.requireSession(request.get("token"))
        (groupId,) = self._required(request, "groupId")
        self._suggestionService.resetActivePoll(groupId, session.userId)

    def _finalizeMeeting(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        (groupId,) = self._required(request, "groupId")
        meeting = self._suggestionService.confirmFinalTime(
            groupId,
            request.get("suggestionId"),
            session.userId,
            request.get("meetingName") or "Group meeting",
        )
        return {
            "meetingId": meeting.meetingId,
            "groupId": meeting.groupId,
            "meetingName": meeting.meetingName,
            "status": meeting.status,
            "scheduledSlots": [
                {"startTime": slot.startTime, "endTime": slot.endTime, "cadence": slot.cadence,
                 **({"repeatUntil": slot.repeatUntil} if slot.repeatUntil else {})}
                for slot in meeting.scheduledSlots
            ],
        }

    def _castVote(self, request: dict) -> list[dict]:
        session = self._authService.requireSession(request.get("token"))
        pollId, choices = self._required(request, "pollId", "choices")
        if not isinstance(choices, list):
            raise ValueError("choices must be a list")
        for choice in choices:
            if not isinstance(choice, dict) or choice.get("suggestionId") is None or choice.get("preference") is None:
                raise ValueError("each choice needs suggestionId and preference")
        votes = [
            self._suggestionService.castVote(session.userId, pollId, choice["suggestionId"], choice["preference"])
            for choice in choices
        ]
        return [
            {
                "voteId": vote.voteId,
                "pollId": vote.pollId,
                "userId": vote.userId,
                "suggestionId": vote.suggestionId,
                "votePreference": vote.votePreference,
            }
            for vote in votes
        ]

    def _getPollStatus(self, request: dict) -> dict:
        session = self._authService.requireSession(request.get("token"))
        (groupId,) = self._required(request, "groupId")
        poll = self._suggestionService.getPollStatus(groupId, session.userId)
        unvoted = self._suggestionService.getUnvotedMembers(groupId, session.userId)
        return self._statusData(poll, unvoted)

    def _activePollDetails(self, request: dict) -> dict | None:
        session = self._authService.requireSession(request.get("token"))
        (groupId,) = self._required(request, "groupId")
        poll = self._suggestionService.findActivePoll(groupId, session.userId)
        if poll is None:
            return None
        return {
            "poll": self._pollData(poll),
            "summary": self.formatPollDetails(poll, compactSuggestions=True),
        }

    def _statusData(self, poll: MeetingPoll, unvoted: list) -> dict:
        data = self._pollData(poll)
        data["voteTally"] = poll.voteTally
        data["alreadyVoted"] = list(poll.alreadyVoted)
        data["unvotedMembers"] = [self._publicUser(member) for member in unvoted]
        return data

    @staticmethod
    def _pollData(poll: MeetingPoll) -> dict:
        return {
            "pollId": poll.pollId,
            "groupId": poll.groupId,
            "closesAt": poll.closesAt,
            "isActive": poll.isActive,
            "suggestions": [
                {
                    "suggestionId": suggestionId,
                    "startTime": slot.startTime,
                    "endTime": slot.endTime,
                    "cadence": slot.cadence,
                    **({"repeatUntil": slot.repeatUntil} if slot.repeatUntil else {}),
                }
                for suggestionId, slot in poll.suggestions.items()
            ],
        }

    @staticmethod
    def _publicUser(user) -> dict:
        return {
            "userId": user.userId,
            "email": user.email,
            "firstName": user.firstName,
            "lastName": user.lastName,
            "allowEmailReminders": user.allowEmailReminders,
        }

    @staticmethod
    def _required(request: dict, *keys: str) -> list:
        for key in keys:
            if request.get(key) is None:
                raise ValueError(f"{key} is required")
        return [request[key] for key in keys]
