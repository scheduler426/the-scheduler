"""Dedicated unit-test contribution for FR-10 through FR-17.

Functional Requirements covered (see docs/Functional_Requirements.txt):
    FR-10 (3.1.10) Retrieve my groups
    FR-11 (3.1.11) Leave group
    FR-12 (3.1.12) Edit group details
    FR-13 (3.1.13) Remove members from group
    FR-14 (3.1.14) Delete group
    FR-15 (3.1.15) Upload external .ics calendar to user account
    FR-16 (3.1.16) Retrieve availability schedule
    FR-17 (3.1.17) Update availability schedule

Classes under test, with at least three non-trivial cases per class, isolated
from their collaborators with mocks/stubs. Existing tests already exercise
the happy paths and several failure paths through a real DuckDB-backed
Application (tests/test_group_controller.py, tests/test_k1.py,
tests/test_group_membership_service.py, tests/test_membership_controller.py,
tests/test_d3_1.py, tests/test_d3_2.py), so the cases below intentionally
target boundary conditions, call-ordering invariants, and failure/exception
paths that are not already exercised there or anywhere else in tests/:
    scheduler.services.group_service.GroupService
    scheduler.controllers.group_controller.GroupController
    scheduler.repositories.group_repository.GroupRepository
    scheduler.domain.group.Group
    scheduler.services.group_membership_service.GroupMembershipService
    scheduler.controllers.membership_controller.MembershipController
    scheduler.services.user_service.UserService
    scheduler.controllers.user_controller.UserController
    scheduler.domain.external_calendar_file.ExternalCalendarFile
    scheduler.infrastructure.ics_parser.IcsParser
    scheduler.domain.calendar_parser.CalendarParser
    scheduler.repositories.availability_schedule_repository.AvailabilityScheduleRepository
    scheduler.domain.availability_schedule.AvailabilitySchedule

No real database, SMTP/network client, API key, credential, or .env file is
ever read or contacted: every collaborator is a mock/stub from unittest.mock.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import Mock

import pytest

from scheduler.controllers.group_controller import GroupController
from scheduler.controllers.membership_controller import MembershipController
from scheduler.controllers.response import Response
from scheduler.controllers.user_controller import UserController
from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.calendar_parser import CalendarParser
from scheduler.domain.external_calendar_file import ExternalCalendarFile
from scheduler.domain.group import Group
from scheduler.domain.time_slot import TimeSlot
from scheduler.domain.user import User
from scheduler.infrastructure.database import Database
from scheduler.infrastructure.ics_parser import IcsParser
from scheduler.repositories.availability_schedule_repository import AvailabilityScheduleRepository
from scheduler.repositories.group_repository import GroupRepository
from scheduler.services.authentication_service import AuthenticationError
from scheduler.services.group_membership_service import GroupMembershipService
from scheduler.services.group_service import GroupService
from scheduler.services.user_service import UserService


class TestGroupService:
    """FR-10 / FR-12 / FR-14: scheduler.services.group_service.GroupService."""

    def test_GetGroupsReturnsExactlyWhatTheRepositoryProvidesInOrder(self):
        mockGroupRepo = Mock()
        repositoryOrderedGroups = [Group(2, "Later Alphabetically"), Group(1, "Earlier Alphabetically")]
        mockGroupRepo.findAllByUserId.return_value = repositoryOrderedGroups
        service = GroupService(mockGroupRepo, Mock())

        result = service.getGroups(42)

        assert result is repositoryOrderedGroups
        mockGroupRepo.findAllByUserId.assert_called_once_with(42)

    def test_ModifyGroupDetailsSendsAPayloadThatKeepsTheNameAndChangesOnlyTheDescription(self):
        mockGroupRepo = Mock()
        mockGroupRepo.findById.return_value = Group(5, "Original Name", "Original description")
        mockGroupRepo.isMember.return_value = True
        service = GroupService(mockGroupRepo, Mock())

        service.modifyGroupDetails(5, None, "New description only", 1)

        savedGroup = mockGroupRepo.save.call_args.args[0]
        assert savedGroup.groupId == 5
        assert savedGroup.groupName == "Original Name"
        assert savedGroup.description == "New description only"

    def test_DeleteGroupRemovesGroupFilesBeforeDeletingTheGroupRow(self):
        callOrder = []
        mockGroupRepo = Mock()
        mockGroupRepo.findById.return_value = Group(9, "G")
        mockGroupRepo.isMember.return_value = True
        mockGroupRepo.delete.side_effect = lambda groupId: callOrder.append("deleteGroup")
        mockFileService = Mock()
        mockFileService.removeGroupFiles.side_effect = lambda groupId, userId: callOrder.append("removeFiles")
        service = GroupService(mockGroupRepo, mockFileService)

        service.deleteGroup(9, 1)

        assert callOrder == ["removeFiles", "deleteGroup"]


class TestGroupController:
    """FR-10 / FR-12 / FR-14: scheduler.controllers.group_controller.GroupController."""

    def test_HandleDeleteGroupMapsAServiceRuntimeErrorToAFileErrorResponse(self):
        mockGroupService = Mock()
        mockGroupService.deleteGroup.side_effect = RuntimeError("Storage unavailable")
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = GroupController(mockGroupService, mockAuthService)

        response = controller.handleDeleteGroup({"token": "tok", "groupId": 9})

        assert response.status == Response.FILE_ERROR
        assert response.message == "Storage unavailable"

    def test_HandleEditGroupRequiresGroupIdBeforeCallingTheService(self):
        mockGroupService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = GroupController(mockGroupService, mockAuthService)

        response = controller.handleEditGroup({"token": "tok", "name": "New name"})

        assert response.status == Response.INVALID
        assert response.message == "groupId is required"
        mockGroupService.modifyGroupDetails.assert_not_called()

    def test_FetchUserGroupsNeverCallsTheServiceWhenTheSessionIsNotActive(self):
        mockGroupService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.side_effect = AuthenticationError("Session is not active")
        controller = GroupController(mockGroupService, mockAuthService)

        with pytest.raises(AuthenticationError):
            controller.fetchUserGroups("expired-token")

        mockGroupService.getGroups.assert_not_called()


class TestGroupRepository:
    """FR-10 / FR-12 / FR-14: scheduler.repositories.group_repository.GroupRepository."""

    def test_FindAllByUserIdDefaultsANullDescriptionColumnToEmptyStringForEachGroup(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchall=Mock(return_value=[(1, "Group A", None), (2, "Group B", "desc")]))
        repo = GroupRepository(mockDb)

        groups = repo.findAllByUserId(7)

        assert [group.description for group in groups] == ["", "desc"]
        executedQuery, boundParams = mockDb.sql.call_args.args
        assert boundParams == [7]

    def test_SaveIssuesInsertWhenGroupIdIsNoneAndReturnsTheGeneratedId(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchone=Mock(return_value=(42,)))
        repo = GroupRepository(mockDb)
        newGroup = Group(None, "New Group", "desc")

        returnedId = repo.save(newGroup)

        assert returnedId == 42
        executedQuery, boundParams = mockDb.sql.call_args.args
        assert "INSERT INTO groups" in executedQuery
        assert boundParams == ["New Group", "desc"]

    def test_DeleteRemovesVoteAndMeetingDependentRowsBeforeTheGroupsRow(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchone=Mock(return_value=None))
        repo = GroupRepository(mockDb)

        repo.delete(3)

        executedQueries = [call.args[0] for call in mockDb.sql.call_args_list]
        votesIndex = next(i for i, sql in enumerate(executedQueries) if "DELETE FROM votes" in sql)
        rosterIndex = next(i for i, sql in enumerate(executedQueries) if "DELETE FROM groupRoster" in sql)
        groupsIndex = next(i for i, sql in enumerate(executedQueries) if "DELETE FROM groups " in sql)
        assert votesIndex < groupsIndex
        assert rosterIndex < groupsIndex


class TestGroupDomain:
    """FR-12: scheduler.domain.group.Group."""

    @pytest.mark.parametrize("blankName", ["", "   "])
    def test_BlankOrWhitespaceOnlyGroupNameRaisesValueError(self, blankName):
        with pytest.raises(ValueError, match="groupName is required"):
            Group(None, blankName)

    def test_GroupNameIsStrippedOfSurroundingWhitespaceOnConstruction(self):
        group = Group(None, "  Study Group  ")
        assert group.groupName == "Study Group"

    def test_NoneDescriptionNormalizesToEmptyStringNotNone(self):
        group = Group(None, "G", None)
        assert group.description == ""
        assert group.description is not None


class TestGroupMembershipService:
    """FR-11 / FR-13: scheduler.services.group_membership_service.GroupMembershipService."""

    def test_LeaveGroupRaisesLookupErrorAndNeverCallsRemoveWhenCallerIsNotAMember(self):
        mockGroupRepo = Mock()
        mockGroupRepo.isMember.return_value = False
        service = GroupMembershipService(mockGroupRepo, Mock(), Mock(), Mock(), Mock())

        with pytest.raises(LookupError, match="User is not a member of this group"):
            service.leaveGroup(17, 5)

        mockGroupRepo.removeMember.assert_not_called()

    def test_RemoveMemberFromRosterNeverCallsRemoveWhenTheTargetIsNotAMember(self):
        mockGroupRepo = Mock()
        mockGroupRepo.isMember.side_effect = lambda groupId, userId: userId == 1
        service = GroupMembershipService(mockGroupRepo, Mock(), Mock(), Mock(), Mock())

        with pytest.raises(LookupError, match="User is not a member of this group"):
            service.removeMemberFromRoster(5, 99, 1)

        mockGroupRepo.removeMember.assert_not_called()

    def test_GetMembersRaisesLookupErrorForAnUnknownGroupBeforeCheckingMembership(self):
        mockGroupRepo = Mock()
        mockGroupRepo.findById.return_value = None
        service = GroupMembershipService(mockGroupRepo, Mock(), Mock(), Mock(), Mock())

        with pytest.raises(LookupError, match="Group not found"):
            service.getMembers(999, 1)

        mockGroupRepo.isMember.assert_not_called()


class TestMembershipController:
    """FR-11 / FR-13: scheduler.controllers.membership_controller.MembershipController."""

    def test_HandleRemoveMemberRequiresTargetUserIdBeforeCallingTheService(self):
        mockService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = MembershipController(mockService, mockAuthService)

        response = controller.handleRemoveMember({"token": "tok", "groupId": 5})

        assert response.status == Response.INVALID
        assert response.message == "targetUserId is required"
        mockService.removeMemberFromRoster.assert_not_called()

    def test_GetGroupMembersProjectsOnlyThePublicFieldsFromEachUser(self):
        mockService = Mock()
        mockService.getMembers.return_value = [User(1, "a@ilstu.edu", "hash", "Ada", "Lovelace")]
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = MembershipController(mockService, mockAuthService)

        response = controller.handleGetGroupMembers({"token": "tok", "groupId": 5})

        assert response.data == [{"userId": 1, "email": "a@ilstu.edu", "firstName": "Ada", "lastName": "Lovelace"}]

    def test_HandleLeaveGroupMapsAServiceLookupErrorToANotFoundResponse(self):
        mockService = Mock()
        mockService.leaveGroup.side_effect = LookupError("User is not a member of this group")
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = MembershipController(mockService, mockAuthService)

        response = controller.handleLeaveGroup({"token": "tok", "groupId": 5})

        assert response.status == Response.NOT_FOUND
        assert response.message == "User is not a member of this group"


class TestUserServiceCalendarAndAvailability:
    """FR-15 / FR-16 / FR-17: scheduler.services.user_service.UserService."""

    def test_GetAvailabilityScheduleRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.getAvailabilitySchedule(1)

    def test_SaveManualScheduleRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.saveManualSchedule(1, [])

    def test_AddBlockedScheduleSlotsRaisesWhenNoScheduleRepositoryWasWired(self):
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=None,
        )
        with pytest.raises(RuntimeError, match="AvailabilityScheduleRepository is required"):
            service.addBlockedScheduleSlots(1, [])

    def test_AddBlockedScheduleSlotsMergesWithExistingSlotsInsteadOfReplacingThem(self):
        existingSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        newSlot = TimeSlot(datetime(2026, 11, 5, 9, 0), datetime(2026, 11, 5, 10, 0), "once")
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(1, [existingSlot])
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=mockScheduleRepo,
        )

        service.addBlockedScheduleSlots(1, [newSlot])

        savedSchedule = mockScheduleRepo.save.call_args.args[0]
        savedSlots = savedSchedule.retrieveAvailabilitySchedule()
        assert savedSlots == [existingSlot, newSlot]

    def test_AddBlockedScheduleSlotsSkipsAnExactDuplicateOfAnExistingSlot(self):
        existingSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        duplicateSlot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(1, [existingSlot])
        service = UserService(
            userRepo=Mock(),
            hasher=Mock(),
            emailService=Mock(),
            templateFactory=Mock(),
            scheduleRepo=mockScheduleRepo,
        )

        service.addBlockedScheduleSlots(1, [duplicateSlot])

        savedSchedule = mockScheduleRepo.save.call_args.args[0]
        assert savedSchedule.retrieveAvailabilitySchedule() == [existingSlot]

    def test_ImportIcsCalendarNeverParsesOrSavesWhenValidateFormatRejectsTheFile(self):
        mockScheduleRepo = Mock()
        mockParser = Mock()
        mockParser.validateFormat.return_value = False
        service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=mockScheduleRepo, parser=mockParser)

        with pytest.raises(ValueError, match="The file is not a valid calendar"):
            service.importIcsCalendar(1, "cal.ics", b"not a calendar")

        mockParser.parseToSlots.assert_not_called()
        mockScheduleRepo.save.assert_not_called()

    def test_ImportIcsCalendarSavesAScheduleBuiltFromExactlyTheSlotsTheParserReturned(self):
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(7, [])
        mockParser = Mock()
        mockParser.validateFormat.return_value = True
        sentinelSlots = [Mock(), Mock()]
        mockParser.parseToSlots.return_value = sentinelSlots
        mockParser.importWarnings = []
        service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=mockScheduleRepo, parser=mockParser)

        service.importIcsCalendar(7, "cal.ics", b"ICS BYTES")

        savedSchedule = mockScheduleRepo.save.call_args.args[0]
        assert savedSchedule.userId == 7
        assert savedSchedule.retrieveAvailabilitySchedule() == sentinelSlots

    def test_ImportIcsCalendarReturnsEmptyWarningsWhenTheParserHasNoImportWarningsAttribute(self):
        mockScheduleRepo = Mock()
        mockScheduleRepo.findByUserId.return_value = AvailabilitySchedule(1, [])

        class ParserWithoutWarningsAttribute:
            def validateFormat(self, fileBytes):
                return True

            def parseToSlots(self, fileBytes):
                return []

        service = UserService(
            Mock(), Mock(), Mock(), Mock(), scheduleRepo=mockScheduleRepo, parser=ParserWithoutWarningsAttribute()
        )

        warnings = service.importIcsCalendar(1, "cal.ics", b"ICS")

        assert warnings == []


class TestUserControllerCalendarAndSchedule:
    """FR-15 / FR-16 / FR-17: scheduler.controllers.user_controller.UserController."""

    def test_HandleUploadIcsRejectsNonBytesFileContentBeforeCallingTheService(self):
        mockUserService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = UserController(mockUserService, mockAuthService, Mock())

        response = controller.handleUploadIcs({"token": "tok", "fileName": "cal.ics", "fileBytes": "not-bytes"})

        assert response.status == Response.INVALID
        assert response.message == "fileBytes must be bytes"
        mockUserService.importIcsCalendar.assert_not_called()

    def test_HandleUpdateScheduleRejectsSlotsThatAreNotAList(self):
        mockUserService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = UserController(mockUserService, mockAuthService, Mock())

        response = controller.handleUpdateSchedule({"token": "tok", "slots": {"startTime": "2026-01-01T00:00:00"}})

        assert response.status == Response.INVALID
        assert response.message == "slots must be a list"
        mockUserService.saveManualSchedule.assert_not_called()

    def test_HandleUpdateScheduleRejectsASlotMissingTheCadenceKey(self):
        mockUserService = Mock()
        mockAuthService = Mock()
        mockAuthService.requireSession.return_value = Mock(userId=1)
        controller = UserController(mockUserService, mockAuthService, Mock())
        incompleteSlot = [{"startTime": "2026-01-01T00:00:00", "endTime": "2026-01-01T01:00:00"}]

        response = controller.handleUpdateSchedule({"token": "tok", "slots": incompleteSlot})

        assert response.status == Response.INVALID
        assert response.message == "cadence is required"
        mockUserService.saveManualSchedule.assert_not_called()


class TestExternalCalendarFile:
    """FR-15: scheduler.domain.external_calendar_file.ExternalCalendarFile."""

    def test_ConstructorExposesAllFourFieldsThroughReadOnlyProperties(self):
        uploadedAt = datetime(2026, 1, 1, 12, 0)
        file = ExternalCalendarFile("cal.ics", 123, b"bytes", uploadedAt)

        assert file.fileName == "cal.ics"
        assert file.fileSize == 123
        assert file.fileContent == b"bytes"
        assert file.uploadedAt == uploadedAt

    def test_FileSizeIsWhateverTheCallerSuppliesRegardlessOfActualContentLength(self):
        file = ExternalCalendarFile("cal.ics", 999999, b"tiny", datetime(2026, 1, 1))

        assert file.fileSize == 999999
        assert len(file.fileContent) == 4

    def test_TwoInstancesWithIdenticalFieldValuesAreNotEqualSinceNoValueEqualityIsDefined(self):
        sharedTimestamp = datetime(2026, 1, 1)
        first = ExternalCalendarFile("cal.ics", 10, b"abcdefghij", sharedTimestamp)
        second = ExternalCalendarFile("cal.ics", 10, b"abcdefghij", sharedTimestamp)

        assert first != second


class TestIcsParserValidateFormat:
    """FR-15: scheduler.infrastructure.ics_parser.IcsParser."""

    def test_ValidateFormatRejectsEmptyBytes(self):
        assert IcsParser().validateFormat(b"") is False

    def test_ValidateFormatRejectsACalendarEventThatIsNeverClosed(self):
        unclosedEvent = b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:20261103T150000Z\r\n"
        assert IcsParser().validateFormat(unclosedEvent) is False

    def test_ValidateFormatAcceptsAFoldedSummaryLineSplitAcrossPhysicalLines(self):
        foldedCalendar = (
            b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Long event ti\r\n tle\r\n"
            b"DTSTART:20261103T150000Z\r\nDTEND:20261103T160000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        assert IcsParser().validateFormat(foldedCalendar) is True


class TestCalendarParserAbstractContract:
    """FR-15: scheduler.domain.calendar_parser.CalendarParser."""

    def test_CannotInstantiateCalendarParserDirectly(self):
        with pytest.raises(TypeError):
            CalendarParser()

    def test_SubclassMissingOneAbstractMethodCannotBeInstantiatedEither(self):
        class OnlyParses(CalendarParser):
            def parseToSlots(self, fileBytes):
                return []

        with pytest.raises(TypeError):
            OnlyParses()

    def test_SubclassImplementingBothAbstractMethodsCanBeInstantiatedAndUsedPolymorphically(self):
        class AlwaysValidParser(CalendarParser):
            def validateFormat(self, fileBytes):
                return True

            def parseToSlots(self, fileBytes):
                return []

        parser: CalendarParser = AlwaysValidParser()

        assert parser.validateFormat(b"anything") is True
        assert parser.parseToSlots(b"anything") == []


class TestAvailabilityScheduleRepository:
    """FR-16 / FR-17: scheduler.repositories.availability_schedule_repository.AvailabilityScheduleRepository."""

    def test_FindByUserIdReturnsAnEmptyScheduleRatherThanNoneWhenNoRowsAreStored(self):
        mockDb = Mock(spec=Database)
        mockDb.sql.return_value = Mock(fetchall=Mock(return_value=[]))
        repo = AvailabilityScheduleRepository(mockDb)

        schedule = repo.findByUserId(5)

        assert schedule.userId == 5
        assert schedule.retrieveAvailabilitySchedule() == []

    def test_SaveRaisesValueErrorAndNeverTouchesTheDatabaseForAScheduleWithNoUserId(self):
        mockDb = Mock(spec=Database)
        repo = AvailabilityScheduleRepository(mockDb)
        unassignedSchedule = AvailabilitySchedule(None, [])

        with pytest.raises(ValueError, match="Cannot save a schedule that is not tied to a user"):
            repo.save(unassignedSchedule)

        mockDb.sql.assert_not_called()

    def test_SaveDeletesAllExistingSlotsBeforeInsertingEachNewOne(self):
        mockDb = Mock(spec=Database)
        repo = AvailabilityScheduleRepository(mockDb)
        slot = TimeSlot(datetime(2026, 1, 1, 9, 0), datetime(2026, 1, 1, 10, 0), "once")
        schedule = AvailabilitySchedule(3, [slot, slot])

        repo.save(schedule)

        executedQueries = [call.args[0] for call in mockDb.sql.call_args_list]
        assert executedQueries[0].startswith("DELETE FROM availabilitySlots")
        assert all("INSERT INTO availabilitySlots" in query for query in executedQueries[1:])
        assert len(executedQueries) == 3


class TestAvailabilityScheduleDomain:
    """FR-16 / FR-17: scheduler.domain.availability_schedule.AvailabilitySchedule."""

    def test_RetrieveAvailabilityScheduleReturnsACopySoCallerMutationDoesNotAffectInternalState(self):
        slot = TimeSlot(datetime(2026, 1, 1, 9, 0), datetime(2026, 1, 1, 10, 0))
        schedule = AvailabilitySchedule(1, [slot])
        returnedSlots = schedule.retrieveAvailabilitySchedule()

        returnedSlots.append(TimeSlot(datetime(2026, 1, 2, 9, 0), datetime(2026, 1, 2, 10, 0)))

        assert len(schedule.retrieveAvailabilitySchedule()) == 1

    def test_UpdateAvailabilityScheduleReplacesTheEntireListRatherThanAppendingToIt(self):
        firstSlot = TimeSlot(datetime(2026, 1, 1, 9, 0), datetime(2026, 1, 1, 10, 0))
        secondSlot = TimeSlot(datetime(2026, 1, 2, 9, 0), datetime(2026, 1, 2, 10, 0))
        schedule = AvailabilitySchedule(1, [firstSlot])

        schedule.updateAvailabilitySchedule([secondSlot])

        assert schedule.retrieveAvailabilitySchedule() == [secondSlot]

    def test_ClearAvailabilityScheduleOnAnAlreadyEmptyScheduleStaysEmptyWithoutRaising(self):
        schedule = AvailabilitySchedule(1)

        schedule.clearAvailabilitySchedule()

        assert schedule.retrieveAvailabilitySchedule() == []
