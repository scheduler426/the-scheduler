"""Creates, edits, lists, and deletes groups.

GroupRepository stores the group and records the creator as a member.
deleteGroup goes through GroupRepository, which also deletes that group's
polls, meetings, invitations, and members. This service does not invite
members or schedule meetings.
"""

from __future__ import annotations

from typing import Optional

from scheduler.domain.group import Group
from scheduler.domain.user import User
from scheduler.services.group_file_service import GroupFileService
from scheduler.repositories.group_repository import GroupRepository


class GroupService:
    """Group records for someone creating or listing them.

    createGroup saves the group, then adds userId as a member.
    modifyGroupDetails leaves a name or description unchanged when the
    caller passes None.
    """
    def __init__(self, groupRepo: GroupRepository, fileService: GroupFileService):
        self._groupRepo = groupRepo
        self._fileService = fileService

    def createGroup(self, userId: int, name: str, desc: str = "") -> Group:
        """Save the group, add the creator as a member, and return the stored group."""
        groupId = self._groupRepo.save(Group(None, name, desc))
        self._groupRepo.addMember(groupId, userId)
        return self._requireGroup(groupId)

    def modifyGroupDetails(self, groupId: int, name: Optional[str], desc: Optional[str], userId: int) -> None:
        """Update the name, the description, or both. None keeps the current value."""
        group = self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can edit this group")
        self._groupRepo.save(
            Group(
                groupId,
                group.groupName if name is None else name,
                group.description if desc is None else desc,
            )
        )

    def deleteGroup(self, groupId: int, userId: int) -> None:
        """Delete its files and then the group after checking membership."""
        group = self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can delete this group")
        self._fileService.removeGroupFiles(groupId, userId)
        self._groupRepo.delete(groupId)

    def getGroups(self, userId: int) -> list[Group]:
        return self._groupRepo.findAllByUserId(userId)

    def getMembers(self, groupId: int, userId: int) -> list[User]:
        """Return the group's members. Only a member may see them."""
        self._requireGroup(groupId)
        if not self._groupRepo.isMember(groupId, userId):
            raise PermissionError("Only group members can see the member list")
        return self._groupRepo.findMembers(groupId)

    def _requireGroup(self, groupId: int) -> Group:
        group = self._groupRepo.findById(groupId)
        if group is None:
            raise LookupError("Group not found")
        return group
