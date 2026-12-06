"""Creating a group through the group controller."""

from __future__ import annotations

import pytest

from scheduler.application import buildApplication
from scheduler.infrastructure.duckdb_connection import DuckDBConnection


@pytest.fixture
def groupApp():
    app = buildApplication(DuckDBConnection(":memory:"), "test-secret", mailHost="console")
    registered = app.userController.handleRegisterUser(
        {"email": "creator@ilstu.edu", "password": "secret12", "firstName": "Group", "lastName": "Creator"}
    )
    userId = registered.data["userId"]
    token = app.sessionManager.createSession(userId).token
    yield app, token, userId
    app.close()


def test_createGroupStoresGroupAndAddsCreatorAsMember(groupApp):
    app, token, userId = groupApp

    response = app.groupController.handleCreateGroup(
        {"token": token, "name": "Study group", "description": "Calculus"}
    )

    assert response.status == "ok"
    assert response.data["groupName"] == "Study group"
    assert response.data["description"] == "Calculus"
    groupId = response.data["groupId"]
    assert app.database.sql(
        "SELECT 1 FROM groupRoster WHERE groupId = ? AND userId = ?", [groupId, userId]
    ).fetchone() == (1,)
    assert app.groupController.handleGetMyGroups({"token": token}).data == [response.data]
