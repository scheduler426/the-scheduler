"""Accepting a group invitation through the membership controller."""

from __future__ import annotations

import pytest

from scheduler.application import buildApplication
from scheduler.infrastructure.duckdb_connection import DuckDBConnection


@pytest.fixture
def inviteApp():
    app = buildApplication(DuckDBConnection(":memory:"), "test-secret", mailHost="console")
    sender = app.userController.handleRegisterUser(
        {"email": "sender@ilstu.edu", "password": "secret12", "firstName": "Group", "lastName": "Member"}
    )
    senderToken = app.sessionManager.createSession(sender.data["userId"]).token
    group = app.groupController.handleCreateGroup({"token": senderToken, "name": "Study group"})
    yield app, senderToken, group.data["groupId"]
    app.close()


def test_acceptingInviteAddsUserToGroupAndMarksInviteAccepted(inviteApp):
    app, senderToken, groupId = inviteApp
    invitee = app.userController.handleRegisterUser(
        {"email": "invitee@ilstu.edu", "password": "secret12", "firstName": "Invited", "lastName": "Student"}
    )
    inviteeId = invitee.data["userId"]
    inviteeToken = app.sessionManager.createSession(inviteeId).token
    invitation = app.membershipController.handleSendInvite(
        {"token": senderToken, "groupId": groupId, "emails": ["invitee@ilstu.edu"]}
    ).data[0]

    response = app.membershipController.handleAcceptInvite(
        {"token": inviteeToken, "inviteToken": invitation["inviteToken"]}
    )

    assert response.status == "ok"
    assert app.database.sql(
        "SELECT 1 FROM groupRoster WHERE groupId = ? AND userId = ?", [groupId, inviteeId]
    ).fetchone() == (1,)
    assert app.database.sql(
        "SELECT status FROM groupInvitations WHERE inviteToken = ?", [invitation["inviteToken"]]
    ).fetchone() == ("accepted",)
