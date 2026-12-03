# Tests for D3-3: generate and reset meeting suggestions

import time
from datetime import datetime

from scheduler.application import buildApplication
from scheduler.infrastructure.duckdb_connection import DuckDBConnection
from scheduler.repositories.group_file_repository import GroupFileRepository
from scheduler.repositories.group_repository import GroupRepository
from scheduler.services.group_file_service import GroupFileService
from scheduler.services.group_service import GroupService

WEEKLY = {"startTime": datetime(2026, 11, 2, 15, 0), "endTime": datetime(2026, 11, 2, 16, 0), "cadence": "weekly"}
WINDOW = {"windowStart": datetime(2026, 11, 2, 9, 0), "windowEnd": datetime(2026, 11, 2, 17, 0)}
# Blocks the entire WINDOW, every week.
FULL_WINDOW_BLOCK = {
    "startTime": datetime(2026, 11, 2, 9, 0), "endTime": datetime(2026, 11, 2, 17, 0), "cadence": "weekly"
}
MORNING_BLOCK = {"startTime": datetime(2026, 11, 2, 9, 0), "endTime": datetime(2026, 11, 2, 11, 0), "cadence": "weekly"}
AFTERNOON_BLOCK = {
    "startTime": datetime(2026, 11, 2, 15, 0), "endTime": datetime(2026, 11, 2, 17, 0), "cadence": "weekly"
}


def makeApp():
    return buildApplication(DuckDBConnection(":memory:"), secretKey="test-secret", mailHost="console")


def makeUser(app, number, slots=None):
    # Register and log in a user. Optionally give them availability.
    email = f"user{number}@ilstu.edu"
    app.userController.handleRegisterUser(
        {"email": email, "password": "secret12", "firstName": "User", "lastName": str(number)}
    )
    token = app.authController.handleLogin({"email": email, "password": "secret12"}).data["token"]
    userId = app.sessionManager.getSession(token).userId
    if slots is not None:
        app.userController.handleUpdateSchedule({"token": token, "slots": slots})
    return token, userId


def makeGroup(app, creatorId, memberIds):
    # Create a group and add the other members to it
    groupRepo = GroupRepository(app.database)
    group = GroupService(groupRepo, GroupFileService(GroupFileRepository(app.database), groupRepo, ".")).createGroup(creatorId, "Project", "")
    for memberId in memberIds:
        groupRepo.addMember(group.groupId, memberId)
    return group.groupId


def makeGroupWithTwoMembers():
    app = makeApp()
    token1, id1 = makeUser(app, 1, [WEEKLY])
    token2, id2 = makeUser(app, 2, [WEEKLY])
    outsiderToken, _ = makeUser(app, 3)
    groupId = makeGroup(app, id1, [id2])
    return app, groupId, token1, outsiderToken


def test_outsider_cannot_generate():
    app, groupId, token1, outsiderToken = makeGroupWithTwoMembers()
    r = app.schedulingController.handleGenerateSuggestions(
        {"token": outsiderToken, "groupId": groupId, **WINDOW}
    )
    assert r.status == "forbidden"


def test_member_generates_weekly_suggestions():
    app, groupId, token1, _ = makeGroupWithTwoMembers()
    r = app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert r.status == "ok"
    assert len(r.data["suggestions"]) >= 1
    assert all(s["cadence"] == "weekly" for s in r.data["suggestions"])


def test_blocked_time_is_excluded_from_suggestions():
    # Both members block 15:00-16:00 every week; no suggestion may fall there.
    app, groupId, token1, _ = makeGroupWithTwoMembers()
    r = app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert r.status == "ok"
    for suggestion in r.data["suggestions"]:
        assert not (suggestion["startTime"].time() < datetime(2026, 11, 2, 16, 0).time()
                    and suggestion["endTime"].time() > datetime(2026, 11, 2, 15, 0).time())


def test_one_members_blocked_time_excludes_it_even_if_others_are_free():
    # member1 blocks 15:00-16:00; member2 has no blocked slots at all (free everywhere).
    # Under correct semantics a meeting is only suitable when nobody is blocked.
    app = makeApp()
    token1, id1 = makeUser(app, 1, [WEEKLY])
    token2, id2 = makeUser(app, 2)
    groupId = makeGroup(app, id1, [id2])
    r = app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert r.status == "ok"
    for suggestion in r.data["suggestions"]:
        assert not (suggestion["startTime"].time() < datetime(2026, 11, 2, 16, 0).time()
                    and suggestion["endTime"].time() > datetime(2026, 11, 2, 15, 0).time())


def test_suggestions_avoid_every_members_blocked_time():
    # member1 blocks 9-11, member2 blocks 15-17; only 11-15 is free for both.
    app = makeApp()
    token1, id1 = makeUser(app, 1, [MORNING_BLOCK])
    token2, id2 = makeUser(app, 2, [AFTERNOON_BLOCK])
    groupId = makeGroup(app, id1, [id2])
    r = app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert r.status == "ok"
    assert len(r.data["suggestions"]) >= 1
    for suggestion in r.data["suggestions"]:
        assert suggestion["startTime"].time() >= datetime(2026, 11, 2, 11, 0).time()
        assert suggestion["endTime"].time() <= datetime(2026, 11, 2, 15, 0).time()


def test_bad_cadence_is_invalid():
    app, groupId, token1, _ = makeGroupWithTwoMembers()
    r = app.schedulingController.handleGenerateSuggestions(
        {"token": token1, "groupId": groupId, "cadence": "monthly", **WINDOW}
    )
    assert r.status == "invalid"


def test_fully_blocked_window_is_invalid():
    # Both members block the entire requested window, so no candidate is free for everyone.
    app = makeApp()
    token1, id1 = makeUser(app, 1, [FULL_WINDOW_BLOCK])
    token2, id2 = makeUser(app, 2, [FULL_WINDOW_BLOCK])
    groupId = makeGroup(app, id1, [id2])
    r = app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert r.status == "invalid"
    assert r.message == "No member availability matches the requested constraints"


def test_reset_twice_is_ok():
    app, groupId, token1, _ = makeGroupWithTwoMembers()
    app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId, **WINDOW})
    assert app.schedulingController.handleResetPoll({"token": token1, "groupId": groupId}).status == "ok"
    assert app.schedulingController.handleResetPoll({"token": token1, "groupId": groupId}).status == "ok"


def test_outsider_cannot_reset():
    app, groupId, token1, outsiderToken = makeGroupWithTwoMembers()
    r = app.schedulingController.handleResetPoll({"token": outsiderToken, "groupId": groupId})
    assert r.status == "forbidden"


def test_nineteen_members_finish_under_two_seconds():
    app = makeApp()
    firstToken, firstId = makeUser(app, 1, [WEEKLY])
    others = [makeUser(app, n, [WEEKLY])[1] for n in range(2, 20)]
    groupId = makeGroup(app, firstId, others)
    start = time.perf_counter()
    r = app.schedulingController.handleGenerateSuggestions({"token": firstToken, "groupId": groupId, **WINDOW})
    elapsed = time.perf_counter() - start
    assert r.status == "ok"
    assert elapsed < 2

def test_missing_window_is_invalid():
    app, groupId, token1, _ = makeGroupWithTwoMembers()
    assert app.schedulingController.handleGenerateSuggestions({"token": token1, "groupId": groupId}).status == "invalid"
    assert app.schedulingController.handleGenerateSuggestions({"token": token1, **WINDOW}).status == "invalid"