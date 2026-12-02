"""Listing a group's members and files through the controllers."""

from __future__ import annotations

import pytest

from scheduler.application import buildApplication
from scheduler.infrastructure.duckdb_connection import DuckDBConnection


@pytest.fixture
def twoUsers(tmp_path, monkeypatch):
    monkeypatch.setenv("GROUP_FILE_DIR", str(tmp_path))
    app = buildApplication(DuckDBConnection(":memory:"), "test-secret", mailHost="console")
    tokens = []
    for name in ("ada", "bo"):
        user = app.userController.handleRegisterUser(
            {"email": f"{name}@ilstu.edu", "password": "secret12", "firstName": name.title(), "lastName": "Student"}
        )
        tokens.append(app.sessionManager.createSession(user.data["userId"]).token)
    groupId = app.groupController.handleCreateGroup({"token": tokens[0], "name": "IT 426"}).data["groupId"]
    yield app, tokens[0], tokens[1], groupId
    app.close()


def test_memberSeesMemberList(twoUsers):
    app, adaToken, _, groupId = twoUsers
    response = app.membershipController.handleGetGroupMembers({"token": adaToken, "groupId": groupId})
    assert response.status == "ok"
    assert [m["email"] for m in response.data] == ["ada@ilstu.edu"]
    assert set(response.data[0]) == {"userId", "email", "firstName", "lastName"}


def test_nonMemberCannotSeeMemberList(twoUsers):
    app, _, boToken, groupId = twoUsers
    response = app.membershipController.handleGetGroupMembers({"token": boToken, "groupId": groupId})
    assert response.status == "forbidden"


def test_memberListNeedsGroupId(twoUsers):
    app, adaToken, _, _ = twoUsers
    assert app.membershipController.handleGetGroupMembers({"token": adaToken}).status == "invalid"


def test_unknownGroupMemberListIsNotFound(twoUsers):
    app, adaToken, _, _ = twoUsers
    assert app.membershipController.handleGetGroupMembers({"token": adaToken, "groupId": 999}).status == "notFound"


def test_memberSeesFileList(twoUsers):
    app, adaToken, _, groupId = twoUsers
    assert app.groupFileController.handleListFiles({"token": adaToken, "groupId": groupId}).data == []
    upload = app.groupFileController.handleUploadFile(
        {"token": adaToken, "groupId": groupId, "fileName": "notes.txt", "fileBytes": b"hi"}
    )
    response = app.groupFileController.handleListFiles({"token": adaToken, "groupId": groupId})
    assert response.status == "ok"
    assert [(f["fileId"], f["fileName"]) for f in response.data] == [(upload.data["fileId"], "notes.txt")]


def test_nonMemberCannotSeeFileList(twoUsers):
    app, _, boToken, groupId = twoUsers
    assert app.groupFileController.handleListFiles({"token": boToken, "groupId": groupId}).status == "forbidden"
