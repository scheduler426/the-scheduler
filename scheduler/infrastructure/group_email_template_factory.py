# Builds the text of group emails.

from __future__ import annotations

import html


class GroupEmailTemplateFactory:
    def __init__(self):
        self.templateCache: dict[str, str] = {}

    # A normal invitation letter. The code stays the last word so callers can read it back.
    def buildInvitationEmail(self, groupName: str, token: str, inviterName: str, inviteeEmail: str) -> str:
        return (
            "Hello,\n"
            "\n"
            f'{inviterName} invited you to the scheduling group "{groupName}" on The Scheduler.\n'
            "\n"
            "Open The Scheduler and accept the invitation with the code below. "
            f"This message was sent to {inviteeEmail}. The code expires in 7 days. "
            "If you were not expecting this invitation, you can ignore it.\n"
            "\n"
            f"Your invitation code is {token}\n"
        )

    def buildInvitationHtml(self, groupName: str, token: str, inviterName: str, inviteeEmail: str) -> str:
        """The same letter as HTML, with no links or images."""
        escaped = html.escape
        return (
            "<!DOCTYPE html><html><body>"
            "<p>Hello,</p>"
            f"<p>{escaped(inviterName)} invited you to the scheduling group "
            f"&quot;{escaped(groupName)}&quot; on The Scheduler.</p>"
            "<p>Open The Scheduler and accept the invitation with the code below. "
            f"This message was sent to {escaped(inviteeEmail)}. The code expires in 7 days. "
            "If you were not expecting this invitation, you can ignore it.</p>"
            f"<p>Your invitation code is {escaped(token)}</p>"
            "</body></html>"
        )

    # Text for a reminder: the group name, then the message. No subject.
    def buildReminderEmail(self, groupName: str, message: str) -> str:
        return f'Reminder from your group "{groupName}":\n\n{message}'
