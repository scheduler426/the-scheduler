# the-scheduler

The scheduler helps a group of Illinois State people find a time they can meet. Each person marks when they are free. A group member asks the app to look inside a window of dates and suggest a few times. The group votes, someone locks in a winner, and that time becomes a saved meeting. After that, people can share the meeting, set a reminder, tell the others about a conflict, or cancel.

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

### Configuration

The application requires the following environment variable:
- `SECRET_KEY`: A secret key used for signing session tokens and password reset tokens. Set this before running the app:
  ```bash
  $env:SECRET_KEY = "your-secret-key-here"  # PowerShell
  export SECRET_KEY="your-secret-key-here"   # Bash
  ```

Optional:
- `GROUP_FILE_DIR`: Directory where group file attachments are stored (defaults to `data/group-files`)
- `MAIL_HOST`: SMTP server for sending emails (if not set, emails are simulated)

## Accounts

Register asks for an email, a first name, a last name, and a password. The email is stored in lower case and must end with `@ilstu.edu`. The password must be at least 8 characters and include a letter and a digit. A confirmation email goes out. The account is kept even if that email fails to send. Registering does not sign the person in.

Log in checks the email and password. A missing account and a wrong password look the same. A good login creates a session. A session token is the signed string the app hands back so later requests can show who is signed in. The token lives in memory for this running process, and a session lasts eight hours. Log out drops that session.

The profile is the email, first name, and last name. Updating it can change those three. The password hash stays as it is. Each account also has a reminder flag, on by default, that decides whether group mail and meeting reminders are sent to that person.

A password change needs the current password, then stores a new hash. The new password follows the same length and letter-and-digit rule.

A password reset starts with an email address. If that address has an account, the app emails a reset token. The token is signed and is not stored. It stops working when it expires. An unknown address, a bad address, and a failed email all look the same to the caller. Completing the reset uses that token and a new password. The person is still signed out afterward.

Deleting an account needs the current password. The account goes away, along with that person's group memberships, free time, and votes. Their sessions are removed too.

## Availability

Availability is the times a person has marked as free. A time slot is a start, an end, and a cadence. Cadence is how often the slot repeats: once, daily, or weekly. A daily or weekly slot must be shorter than one day or one week. These slots are free time. A meeting is chosen later, in a separate step.

A person can type their slots. Saving replaces the whole list of free slots. They can also import an `.ics` calendar file. The file must look like a calendar and contain at least one event. Each event that has a start and an end becomes a one-time slot. All-day dates and events with no end are skipped. A successful import replaces the saved free time. A file that is not a calendar is rejected and nothing is saved.

Each person's free slots sit together on an availability schedule. Later, the meeting search asks whether one of those slots covers a possible meeting. Covers means one occurrence of the free slot contains the possible meeting from its start through its end. A weekly free block can cover a time that falls inside one of its repeats.

## Groups

A group has a name and an optional description. The person who creates it becomes the first member. Any member can edit the name, the description, or both. Leaving a field blank on an edit keeps the current value.

Members can see the roster. A member can leave. A member can remove someone else. Removing yourself is refused. That path is for leaving.

Invites go by email to an `@ilstu.edu` address. A member sends the invite. It is saved as pending and lasts seven days, then an email carries a token. The invite stays saved if the email fails. The invited person signs in with that same email and redeems the token to join. They can also decline. An expired or already used invite is refused.

Members can attach files. Allowed types are `.txt`, `.pdf`, and `.docx`, up to 20 MiB. Members can list them, open them, and delete them. Deleting the group removes its files as well.

A manual reminder is an email a member writes and sends to chosen members of the group. Only members who still allow email reminders receive it. An empty message is refused.

## The meeting flow

Someone in the group picks a window, which is a start and an end, a meeting length, and a cadence of once, daily, or weekly. The search also uses a step, which is how far to move between tries, and a cap on how many suggestions to keep. If those are left out, the length is 60 minutes, the step is 30 minutes, the cadence is weekly, and the cap is 5.

MeetingGenerator is the piece that walks the window. It starts at the window start and builds a candidate slot of the chosen length. It then moves forward by one step and builds the next one, and it keeps going while the whole meeting still fits before the window end. Each candidate is a time slot with the meeting's cadence.

A candidate counts when at least one member is free. MeetingGenerator loads every member's availability schedule and asks whether any free slot covers that candidate. The score is how many members can attend. A score of zero is dropped. Higher scores come first. If two scores match, the earlier start comes first.

Overlapping candidates are dropped. After the sort, the generator keeps a candidate only when it does not overlap a slot already kept. Overlap includes later repeats of a daily or weekly slot. It stops at the cap, so at most a handful are kept. With the usual settings, that handful is five.

Those slots become a MeetingPoll. A MeetingPoll is the group's list of suggestions, numbered from 1, plus a close time and the votes collected so far. The poll starts active. If nobody set a close time, it closes in two days. Saving this poll replaces the old one: the group's current active poll is deleted first. If no candidate has even one free member, the new poll is not saved, and the old poll is already gone.

Members vote on each suggestion. The choices are Yes, If need be, and Can't make it. Yes is stored as yes and counts as 1. If need be is stored as maybe and counts as 0.5. Can't make it is stored as no and counts as 0. A second vote from the same person on the same suggestion replaces the first. A vote is refused when the poll is closed, or when the close time has passed, or when that suggestion is not on the poll. The poll status shows the tally for each suggestion and which members have not voted yet. A member counts as having voted once they have any vote on the poll.

Someone finalizes a suggestion. They can name one by its number. If they do not, the highest tally wins, and a tie goes to the earlier start. A winning tally of zero is refused, because that means nobody voted Yes or If need be. Finalizing saves a ScheduledMeeting, closes the poll, and emails the group. A ScheduledMeeting is the saved meeting: a name, a status, and the chosen time slot. The name defaults to "Group meeting". The status starts as scheduled. The email goes to members who allow reminders and says the name, the start, the end, and the cadence. The meeting stays saved if that email fails.

Afterward, a person can list their meetings. That list includes meetings whose status is scheduled. A cancelled meeting drops off the list. They can export one meeting as an `.ics` file, or email one meeting, or email their whole schedule, as an `.ics` attachment. They can set a reminder for a time in the future. The reminder is stored. When that time arrives, it is emailed if the person still allows reminders and the meeting is still scheduled. A failed send stays waiting. If reminders are off, or the meeting was cancelled, the reminder is closed without an email.

A conflict report is an email to the other members who allow reminders. The person includes a reason. Nothing is stored. Cancel marks the meeting cancelled and emails the other members. A second cancel is refused. A cancelled meeting stays cancelled even if the notice email fails.

Reset throws the poll away. It deletes the group's active poll and clears the suggestions the generator was holding, so the group can start over with a new window.

## The CLI

The CLI is the screens. Before sign-in, the welcome screen offers log in, create account, password reset, and redeeming an invite token. After sign-in, the main menu offers profile and availability, groups, and scheduling and meetings. The menus collect what the person typed and pass along the session token. The controllers check that token and turn it into the signed-in user. The services apply the rules: who may act, how suggestions are scored, how votes are weighed, and what gets saved or emailed.
