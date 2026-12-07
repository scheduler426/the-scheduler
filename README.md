# the-scheduler

The scheduler helps a group of Illinois State people find a time they can meet. Each person marks when they are busy. A group member asks the app to look inside a range of dates and suggest a few times when everyone is free. The group votes, someone locks in a winner, and that time becomes a saved meeting. After that, people can share the meeting, set a reminder, tell the others about a conflict, or cancel.

Accounts use an `@ilstu.edu` email. The password is stored as a hash, which is a scrambled form of the password, so the real password is never kept.

## Getting Started

### Install dependencies (one-time setup)
```bash
pip install -r requirements.txt
```

### Run the application
```bash
python -m scheduler.cli
```

This will start the CLI where you can log in, create an account, or reset your password.

### Run the tests
```bash
python -m pytest -q --tb=short
```

This runs the project's pytest test suite.

### Configuration

Optional environment variables:
- `SCHEDULER_SECRET`: Secret key used for signing session and password reset tokens. It defaults to `dev-secret`; set a different value for use outside local development:
  ```bash
  $env:SCHEDULER_SECRET = "your-secret-key-here"  # PowerShell
  export SCHEDULER_SECRET="your-secret-key-here"   # Bash
  ```
- `SCHEDULER_DB`: Database file path (defaults to `data/scheduler.duckdb`)
- `GROUP_FILE_DIR`: Directory where group file attachments are stored (defaults to `data/group-files`)
- `SCHEDULER_SMTP_HOST`: SMTP server host. Set this to `console` to print emails or to `resend` to use Resend.
- `SCHEDULER_SMTP_PORT`: SMTP server port (defaults to `587`)
- `SCHEDULER_SMTP_FROM`: Sender email address
- `SCHEDULER_SMTP_USERNAME`: SMTP username
- `SCHEDULER_SMTP_PASSWORD`: SMTP password
- `RESEND_API_KEY`: Resend API key. `SCHEDULER_RESEND_API_KEY` is also supported.

When no SMTP host or Resend API key is configured, emails are printed to the console instead of sent. The application also loads a `.env` file in the project root for these variables, provided they are not already set in the environment.

## Accounts

Register asks for an email, a first name, a last name, and a password. The email is stored in lower case and must end with `@ilstu.edu`. The password must be at least 8 characters and include a letter and a digit. A confirmation email goes out. The account is kept even if that email fails to send. Registering does not sign the person in.

Log in checks the email and password. A missing account and a wrong password look the same. A good login creates a session. A session token is the signed string the app hands back so later requests can show who is signed in. The token lives in memory for this running process, and a session lasts eight hours. Log out drops that session.

The profile is the email, first name, and last name. Updating it can change those three. The password hash stays as it is. Each account also has a reminder flag, on by default, that decides whether group mail and meeting reminders are sent to that person.

A password change needs the current password, then stores a new hash. The new password follows the same length and letter-and-digit rule.

A password reset starts with an email address. If that address has an account, the app emails a reset token. The token is signed and is not stored. It stops working when it expires. An unknown address, a bad address, and a failed email all look the same to the caller. Completing the reset uses that token and a new password. The person is still signed out afterward.

Deleting an account needs the current password. The account goes away, along with that person's group memberships, blocked times, and votes. Their sessions are removed too.

## Availability

An availability schedule stores the times a person is busy and cannot meet. A blocked time has a start, an end, and a cadence: once, daily, or weekly. Times outside those blocks are treated as free.

A person can enter blocked times or import an `.ics` calendar. Calendar events with a start and end become blocked times; supported repeating classes are expanded into individual occurrences. Importing adds them to the person's existing schedule. Invalid files are rejected without changing that schedule.

The meeting search checks every group member's blocked times. It suggests a time only when nobody is busy during any part of the proposed meeting.

## Groups

A group has a name and an optional description. The person who creates it becomes the first member. Any member can edit the name, the description, or both. Leaving a field blank on an edit keeps the current value.

Members can see the roster. A member can leave. A member can remove someone else. Removing yourself is refused. That path is for leaving.

Invites go by email to an `@ilstu.edu` address. A member sends the invite. It is saved as pending and lasts seven days, then an email carries a token. The invite stays saved if the email fails. The invited person signs in with that same email and redeems the token to join. They can also decline. An expired or already used invite is refused.

Members can attach files. Allowed types are `.txt`, `.pdf`, and `.docx`, up to 20 MiB. Members can list them, open them, and delete them. Deleting the group removes its files as well.

A manual reminder is an email a member writes and sends to chosen members of the group. Only members who still allow email reminders receive it. An empty message is refused.

## The meeting flow

A group member chooses a first and last search date, the hours meetings may happen each day (09:00–22:00 by default), a meeting length, and whether the meeting happens once, daily, or weekly. The last search date is also the last date of a daily or weekly meeting series. The CLI does not ask for a separate repeat end date.

The app tries possible start times every 30 minutes. Each meeting must start and finish within the chosen daily hours and date range. For a one-time meeting, it checks dates throughout the range. For a daily meeting, it looks for one time that works every day from the first date through the last. For a weekly meeting, it looks for a weekday and time in the first seven days that works each week through the last date.

It keeps only times that do not overlap any group member's blocked times, including future occurrences of a daily or weekly meeting. It drops suggestions that overlap one another and keeps up to five by default. One-time suggestions are spread across eligible dates.

Those slots become a MeetingPoll. A MeetingPoll is the group's list of suggestions, numbered from 1, plus a close time and the votes collected so far. The poll starts active. If nobody set a close time, it closes in two days. Generating a new poll deletes the group's active poll first. If no time works for everyone, no new poll is saved and the prior poll is already gone.

Members vote on each suggestion. The choices are Yes, If need be, and Can't make it. Yes is stored as yes and counts as 1. If need be is stored as maybe and counts as 0.5. Can't make it is stored as no and counts as 0. A second vote from the same person on the same suggestion replaces the first. A vote is refused when the poll is closed, or when the close time has passed, or when that suggestion is not on the poll. The poll status shows the tally for each suggestion and which members have not voted yet. A member counts as having voted once they have any vote on the poll.

Someone finalizes a suggestion. They can name one by its number. If they do not, the highest tally wins, and a tie goes to the earlier start. A winning tally of zero is refused, because that means nobody voted Yes or If need be. Finalizing saves a ScheduledMeeting, closes the poll, and emails the group. A ScheduledMeeting is the saved meeting: a name, a status, and the chosen time slot. The name defaults to "Group meeting". The status starts as scheduled. The email goes to members who allow reminders and says the name, the start, the end, and the cadence. The meeting stays saved if that email fails.

Afterward, a person can list their meetings. That list includes meetings whose status is scheduled. A cancelled meeting drops off the list. They can export one meeting as an `.ics` file, or email one meeting, or email their whole schedule, as an `.ics` attachment. They can set a reminder for a time in the future. The reminder is stored. When that time arrives, it is emailed if the person still allows reminders and the meeting is still scheduled. A failed send stays waiting. If reminders are off, or the meeting was cancelled, the reminder is closed without an email.

A conflict report is an email to the other members who allow reminders. The person includes a reason. Nothing is stored. Cancel marks the meeting cancelled and emails the other members. A second cancel is refused. A cancelled meeting stays cancelled even if the notice email fails.

Reset throws the poll away. It deletes the group's active poll and clears the suggestions the generator was holding, so the group can start over with a new window.

## The CLI

The CLI is the screens. Before sign-in, the welcome screen offers log in, create account, password reset, and redeeming an invite token. After sign-in, the main menu offers profile and availability, groups, and scheduling and meetings. The menus collect what the person typed and pass along the session token. The controllers check that token and turn it into the signed-in user. The services apply the rules: who may act, how suggestions are scored, how votes are weighed, and what gets saved or emailed.
