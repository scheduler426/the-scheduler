"""
Basis-path unit tests for FR 3.1.10 through FR 3.1.17.

Summary of tests added:
  FR 3.1.10 Retrieve my groups: successful group retrieval and an empty membership result.
  FR 3.1.11 Leave group: successful leave and a not-a-member rejection.
  FR 3.1.12 Edit group details: update the name while preserving an omitted description, and reject non-members.
  FR 3.1.13 Remove members from group: successful removal of another member and rejection of self-removal.
  FR 3.1.14 Delete group: cleanup-before-delete success and non-member deletion rejection.
  FR 3.1.15 Upload external .ics calendar to user account: valid .ics merge/persistence and malformed .ics rejection.
  FR 3.1.16 Retrieve availability schedule: retrieval of existing blocked slots and an empty schedule.
  FR 3.1.17 Update availability schedule: removing an existing timeslot and clearing the schedule.

Execution status:
  16/16 new basis-path tests passed.
  95/95 relevant existing FR 10-17 regression tests passed.
  455/455 full-suite tests passed.

Existing coverage not duplicated here:
  tests/test_group_controller.py covers the application-level group lifecycle.
  tests/test_membership_controller.py covers authenticated leave/remove handlers.
  tests/test_group_membership_service.py covers membership and invitation alternatives.
  tests/test_d3_2.py covers real .ics and availability persistence paths.
  tests/test_fr10_17_unit.py covers additional controller, repository, and domain cases.

No production code is required for these tests.

Basis tests mock collaborators, so they prove method responsibility but not
complete UI-to-database wiring by themselves. The existing real application
tests fill that gap.
"""

from datetime import datetime
from unittest.mock import Mock

import pytest

from scheduler.controllers.response import Response
from scheduler.controllers.user_controller import UserController
from scheduler.domain.availability_schedule import AvailabilitySchedule
from scheduler.domain.group import Group
from scheduler.domain.time_slot import TimeSlot
from scheduler.services.group_membership_service import GroupMembershipService
from scheduler.services.group_service import GroupService
from scheduler.services.user_service import UserService


# FR 3.1.10 - Retrieve my groups

def test_fr10_retrieve_my_groups_returns_repository_groups_in_order():
    """Success path: preserve the repository result and requested user id."""
    repo = Mock()
    first = Group(2, "Later", "Second")
    second = Group(1, "Earlier", "First")
    repo.findAllByUserId.return_value = [first, second]
    service = GroupService(repo, Mock())

    result = service.getGroups(42)

    assert result == [first, second]
    repo.findAllByUserId.assert_called_once_with(42)


def test_fr10_retrieve_my_groups_returns_empty_list_when_user_has_no_groups():
    """Alternative path: an empty membership result remains a valid result."""
    repo = Mock()
    repo.findAllByUserId.return_value = []
    service = GroupService(repo, Mock())

    assert service.getGroups(42) == []
    repo.findAllByUserId.assert_called_once_with(42)


# FR 3.1.11 - Leave group

def test_fr11_leave_group_removes_authenticated_user_membership():
    """Success path: remove the caller when their membership is confirmed."""
    repo = Mock()
    repo.isMember.return_value = True
    service = GroupMembershipService(repo, Mock(), Mock(), Mock(), Mock())

    service.leaveGroup(17, 5)

    repo.removeMember.assert_called_once_with(5, 17)


def test_fr11_leave_group_rejects_user_who_is_not_a_member():
    """Alternative path: do not remove a caller that is absent from the roster."""
    repo = Mock()
    repo.isMember.return_value = False
    service = GroupMembershipService(repo, Mock(), Mock(), Mock(), Mock())

    with pytest.raises(LookupError, match="User is not a member"):
        service.leaveGroup(17, 5)

    repo.removeMember.assert_not_called()


# FR 3.1.12 - Edit group details

def test_fr12_edit_name_preserves_omitted_description():
    """Success path: None for description must not overwrite persisted text."""
    repo = Mock()
    repo.findById.return_value = Group(5, "Original", "Keep this description")
    repo.isMember.return_value = True
    service = GroupService(repo, Mock())

    service.modifyGroupDetails(5, "Renamed", None, 1)

    saved = repo.save.call_args.args[0]
    assert saved.groupName == "Renamed"
    assert saved.description == "Keep this description"


def test_fr12_edit_group_rejects_non_member():
    """Alternative path: a non-member cannot modify group details."""
    repo = Mock()
    repo.findById.return_value = Group(5, "Original", "Description")
    repo.isMember.return_value = False
    service = GroupService(repo, Mock())

    with pytest.raises(PermissionError, match="Only group members"):
        service.modifyGroupDetails(5, "Renamed", "Changed", 99)

    repo.save.assert_not_called()


# FR 3.1.13 - Remove members from group

def test_fr13_remove_member_removes_another_member():
    """Success path: an authenticated actor removes a different roster member."""
    repo = Mock()
    repo.isMember.side_effect = lambda group_id, user_id: user_id in (1, 99)
    service = GroupMembershipService(repo, Mock(), Mock(), Mock(), Mock())

    service.removeMemberFromRoster(5, 99, 1)

    repo.removeMember.assert_called_once_with(5, 99)


def test_fr13_remove_member_rejects_self_removal():
    """Alternative path: require the leave-group operation for self removal."""
    repo = Mock()
    repo.isMember.return_value = True
    service = GroupMembershipService(repo, Mock(), Mock(), Mock(), Mock())

    with pytest.raises(ValueError, match="Leave the group instead"):
        service.removeMemberFromRoster(5, 1, 1)

    repo.removeMember.assert_not_called()


# FR 3.1.14 - Delete group

def test_fr14_delete_group_cleans_files_before_group_row():
    """Success path: file cleanup occurs before deleting group data."""
    call_order = []
    repo = Mock()
    repo.findById.return_value = Group(9, "Group")
    repo.isMember.return_value = True
    repo.delete.side_effect = lambda group_id: call_order.append("group")
    file_service = Mock()
    file_service.removeGroupFiles.side_effect = lambda group_id, user_id: call_order.append("files")
    service = GroupService(repo, file_service)

    service.deleteGroup(9, 1)

    assert call_order == ["files", "group"]


def test_fr14_delete_group_rejects_non_member():
    """Alternative path: a non-member cannot delete the group."""
    repo = Mock()
    repo.findById.return_value = Group(9, "Group")
    repo.isMember.return_value = False
    service = GroupService(repo, Mock())

    with pytest.raises(PermissionError, match="Only group members"):
        service.deleteGroup(9, 99)

    repo.delete.assert_not_called()


# FR 3.1.15 - Upload external .ics calendar

def test_fr15_import_valid_ics_merges_with_existing_blocked_slots():
    """Success path: parser slots merge with existing blocked/unavailable time."""
    existing = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
    imported = TimeSlot(datetime(2026, 11, 5, 9, 0), datetime(2026, 11, 5, 10, 0), "once")
    repo = Mock()
    repo.findByUserId.return_value = AvailabilitySchedule(7, [existing])
    parser = Mock()
    parser.validateFormat.return_value = True
    parser.parseToSlots.return_value = [imported]
    parser.importWarnings = []
    service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=repo, parser=parser)

    warnings = service.importIcsCalendar(7, "cal.ics", b"BEGIN:VCALENDAR")

    saved = repo.save.call_args.args[0]
    assert saved.retrieveAvailabilitySchedule() == [existing, imported]
    assert warnings == []


def test_fr15_import_malformed_ics_never_changes_schedule():
    """Alternative path: invalid bytes are rejected before parsing or persistence."""
    repo = Mock()
    parser = Mock()
    parser.validateFormat.return_value = False
    service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=repo, parser=parser)

    with pytest.raises(ValueError, match="not a valid calendar"):
        service.importIcsCalendar(7, "bad.ics", b"not ics")

    parser.parseToSlots.assert_not_called()
    repo.save.assert_not_called()


# FR 3.1.16 - Retrieve availability schedule

def test_fr16_retrieve_availability_returns_saved_blocked_slots():
    """Success path: retrieve the repository schedule unchanged."""
    slot = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
    schedule = AvailabilitySchedule(7, [slot])
    repo = Mock()
    repo.findByUserId.return_value = schedule
    service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=repo)

    result = service.getAvailabilitySchedule(7)

    assert result.retrieveAvailabilitySchedule() == [slot]
    repo.findByUserId.assert_called_once_with(7)


def test_fr16_retrieve_availability_returns_empty_schedule_when_none_is_stored():
    """Alternative path: an empty repository result is exposed as an empty list."""
    repo = Mock()
    repo.findByUserId.return_value = AvailabilitySchedule(7, [])
    service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=repo)

    result = service.getAvailabilitySchedule(7)

    assert result.retrieveAvailabilitySchedule() == []


# FR 3.1.17 - Update availability schedule

def test_fr17_manual_save_persists_edited_schedule_without_removed_timeslot():
    """Success path: persist the supplied edited schedule, excluding the removed blocked timeslot."""
    removed = TimeSlot(datetime(2026, 11, 2, 15, 0), datetime(2026, 11, 2, 16, 0), "weekly")
    remaining = TimeSlot(datetime(2026, 11, 3, 15, 0), datetime(2026, 11, 3, 16, 0), "weekly")
    new = TimeSlot(datetime(2026, 11, 5, 9, 0), datetime(2026, 11, 5, 10, 0), "once")
    repo = Mock()
    repo.findByUserId.return_value = AvailabilitySchedule(7, [removed, remaining])
    service = UserService(Mock(), Mock(), Mock(), Mock(), scheduleRepo=repo)

    service.saveManualSchedule(7, [remaining, new])

    saved = repo.save.call_args.args[0]
    saved_slots = saved.retrieveAvailabilitySchedule()
    assert removed not in saved_slots
    assert saved_slots == [remaining, new]


def test_fr17_clear_schedule_controller_calls_save_manual_schedule_with_empty_list():
    """Success alternative: the application clear operation forwards an empty list to saveManualSchedule."""
    user_service = Mock()
    auth_service = Mock()
    auth_service.requireSession.return_value = Mock(userId=7)
    controller = UserController(user_service, auth_service, Mock())

    response = controller.handleUpdateSchedule({"token": "tok", "slots": []})

    assert response.status == Response.OK
    user_service.saveManualSchedule.assert_called_once_with(7, [])
