# Tests by Kaleb: Basis Path testing of two functional requirements
#   FR 27  Cancel Meeting               -> GroupService.cancelMeeting
#   FR 28  Decline Invitation to Group  -> GroupMembershipService.declineInvite

from datetime import datetime, timedelta

import pytest

from scheduler.application import buildApplication
from scheduler.domain.invitation import Invitation
from scheduler.domain.scheduled_meeting import ScheduledMeeting
from scheduler.domain.time_slot import TimeSlot
from scheduler.infrastructure.duckdb_connection import DuckDBConnection
from scheduler.infrastructure.email_service import MailDeliveryError
from scheduler.repositories.group_invitation_repository import GroupInvitationRepository
from scheduler.repositories.group_repository import GroupRepository
from scheduler.repositories.scheduled_meeting_repository import ScheduledMeetingRepository
from scheduler.services.group_membership_service import GroupMembershipService
from scheduler.services.group_service import GroupService


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

class FakeEmailService:
    # Records every bulk email, and fails when told to
    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def sendBulkEmail(self, recipients, subject, body):
        self.sent.append((list(recipients), subject, body))
        if self.fail:
            raise MailDeliveryError("SMTP host is not reachable")


class FakeTemplateFactory:
    # The body is just the message, so the test can compare it directly
    def buildReminderEmail(self, groupName, message):
        return message


def makeUser(app, number):
    email = f"user{number}@ilstu.edu"
    app.userController.handleRegisterUser(
        {"email": email, "password": "secret12", "firstName": "User", "lastName": str(number)}
    )
    token = app.authController.handleLogin({"email": email, "password": "secret12"}).data["token"]
    return token, app.sessionManager.getSession(token).userId


# ===========================================================================
# FR 27: Cancel Meeting
# Unit under test: GroupService.cancelMeeting(meetingId, userId)
#
# Flow graph nodes:
#   1  decision: meetingRepo is None?
#   2  raise RuntimeError
#   3  find the meeting in the user's scheduled meetings
#   4  decision: meeting is None?
#   5  raise LookupError("Meeting not found")
#   6  meeting.cancelMeeting(); meetingRepo.save(meeting)
#   7  build the list of the other members' ids
#   8  try: dispatchManualReminder(...)
#   9  decision: MailDeliveryError raised?
#   10 raise MailDeliveryError("... was cancelled but the notice was not sent")
#   11 return
#   12 end (every exit joins here)
#
# Edges (14): 1-2, 1-3, 2-12, 3-4, 4-5, 4-6, 5-12, 6-7, 7-8, 8-9, 9-10, 9-11, 10-12, 11-12
# Nodes (12), connected components P = 1
# Cyclomatic complexity V(G) = E - N + 2P = 14 - 12 + 2(1) = 4
#
# Independent (basis) paths, one test case each:
#   Path 1 (baseline): 1-3-4-6-7-8-9-11-12    cancelled, notice sent
#   Path 2:            1-2-12                 no meeting repository
#   Path 3:            1-3-4-5-12             meeting not found
#   Path 4:            1-3-4-6-7-8-9-10-12    cancelled, notice failed
# ===========================================================================

def setupCancel(fail=False, withRepo=True):
    # Users 1 and 2 are in a group that has one scheduled meeting
    app = buildApplication(DuckDBConnection(":memory:"), secretKey="test-secret", mailHost="console")
    _, id1 = makeUser(app, 1)
    _, id2 = makeUser(app, 2)
    groupRepo = GroupRepository(app.database)
    meetingRepo = ScheduledMeetingRepository(app.database)
    email = FakeEmailService(fail)
    service = GroupService(
        groupRepo, None, email, FakeTemplateFactory(), meetingRepo if withRepo else None
    )
    group = service.createGroup(id1, "IT 426", "")
    groupRepo.addMember(group.groupId, id2)
    slot = TimeSlot(datetime(2026, 12, 7, 15, 0), datetime(2026, 12, 7, 16, 0), "once")
    meetingId = meetingRepo.save(ScheduledMeeting(None, group.groupId, "IT 426 weekly", [slot]))
    return service, email, meetingRepo, id1, id2, meetingId


def statusOf(meetingRepo, userId, meetingId):
    return next(m.status for m in meetingRepo.findAllByUserId(userId) if m.meetingId == meetingId)


# Path 1 (baseline): 1-3-4-6-7-8-9-11-12
def test_fr27_p1_cancel_and_notify():
    service, email, meetingRepo, id1, id2, meetingId = setupCancel()
    service.cancelMeeting(meetingId, id1)
    assert statusOf(meetingRepo, id1, meetingId) == "cancelled"
    assert len(email.sent) == 1
    recipients, subject, body = email.sent[0]
    assert recipients == ["user2@ilstu.edu"]  # everyone except the person who cancelled
    assert body == '"IT 426 weekly" has been cancelled.'


# Path 2: 1-2-12
def test_fr27_p2_no_meeting_repository():
    service, email, meetingRepo, id1, id2, meetingId = setupCancel(withRepo=False)
    with pytest.raises(RuntimeError, match="required to cancel"):
        service.cancelMeeting(meetingId, id1)
    assert email.sent == []


# Path 3: 1-3-4-5-12
def test_fr27_p3_not_found():
    service, email, meetingRepo, id1, id2, meetingId = setupCancel()
    with pytest.raises(LookupError, match="Meeting not found"):
        service.cancelMeeting(9999, id1)
    assert email.sent == []
    assert statusOf(meetingRepo, id1, meetingId) == "scheduled"


# Path 3 again, reached by a meeting that is already cancelled
def test_fr27_p3_already_cancelled_is_not_found():
    service, email, meetingRepo, id1, id2, meetingId = setupCancel()
    service.cancelMeeting(meetingId, id1)
    with pytest.raises(LookupError):
        service.cancelMeeting(meetingId, id1)


# Path 4: 1-3-4-6-7-8-9-10-12
def test_fr27_p4_mail_failure_keeps_cancelled():
    service, email, meetingRepo, id1, id2, meetingId = setupCancel(fail=True)
    with pytest.raises(MailDeliveryError, match="was cancelled but the notice was not sent"):
        service.cancelMeeting(meetingId, id1)
    assert statusOf(meetingRepo, id1, meetingId) == "cancelled"


# ===========================================================================
# FR 28: Decline Invitation to Group
# Unit under test: GroupMembershipService.declineInvite(inviteToken)
#
# Flow graph nodes:
#   1  invitation = inviteRepo.findByToken(inviteToken)
#   2  decision: invitation is None?
#   3  raise LookupError("Invitation not found")
#   4  decision: invitation.isExpired()?
#   5  raise ValueError("Invitation has expired")
#   6  decision: status is not PENDING?
#   7  raise ValueError("Invitation has already been ...")
#   8  inviteRepo.save(invitation with status DECLINED)
#   9  end (every exit joins here)
#
# Edges (11): 1-2, 2-3, 2-4, 4-5, 4-6, 6-7, 6-8, 3-9, 5-9, 7-9, 8-9
# Nodes (9), connected components P = 1
# Cyclomatic complexity V(G) = E - N + 2P = 11 - 9 + 2(1) = 4
#
# Independent (basis) paths, one test case each:
#   Path 1 (baseline): 1 - 2 - 4 - 6 - 8 - 9   pending invite is declined
#   Path 2:            1 - 2 - 3 - 9           token not found
#   Path 3:            1 - 2 - 4 - 5 - 9       invite has expired
#   Path 4:            1 - 2 - 4 - 6 - 7 - 9   invite was already accepted
# ===========================================================================

TOKEN = "token-abc-123"


def setupDecline(status=Invitation.PENDING, expiresAt=None, saveInvite=True):
    # Only the invitation repository is used by declineInvite, so the rest are None
    app = buildApplication(DuckDBConnection(":memory:"), secretKey="test-secret", mailHost="console")
    inviteRepo = GroupInvitationRepository(app.database)
    service = GroupMembershipService(GroupRepository(app.database), inviteRepo, None, None, None)
    if expiresAt is None:
        expiresAt = datetime.now() + timedelta(days=7)
    if saveInvite:
        inviteRepo.save(Invitation(1, 1, TOKEN, "friend@ilstu.edu", status, expiresAt))
    return service, inviteRepo


# Path 1 (baseline): 1 - 2 - 4 - 6 - 8 - 9
def test_fr28_p1_pending_invite_is_declined():
    service, inviteRepo = setupDecline()
    service.declineInvite(TOKEN)
    saved = inviteRepo.findByToken(TOKEN)
    assert saved.status == Invitation.DECLINED
    assert saved.inviteeEmail == "friend@ilstu.edu"  # the rest of the invite is unchanged
    assert saved.groupId == 1


# Path 2: 1 - 2 - 3 - 9
def test_fr28_p2_token_not_found():
    service, inviteRepo = setupDecline(saveInvite=False)
    with pytest.raises(LookupError, match="Invitation not found"):
        service.declineInvite("no-such-token")


# Path 3: 1 - 2 - 4 - 5 - 9
def test_fr28_p3_expired_invite():
    service, inviteRepo = setupDecline(expiresAt=datetime.now() - timedelta(days=1))
    with pytest.raises(ValueError, match="expired"):
        service.declineInvite(TOKEN)
    assert inviteRepo.findByToken(TOKEN).status == Invitation.PENDING  # not changed


# Path 4: 1 - 2 - 4 - 6 - 7 - 9
def test_fr28_p4_already_accepted_invite():
    service, inviteRepo = setupDecline(status=Invitation.ACCEPTED)
    with pytest.raises(ValueError, match="already been"):
        service.declineInvite(TOKEN)
    assert inviteRepo.findByToken(TOKEN).status == Invitation.ACCEPTED  # not changed