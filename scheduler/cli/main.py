"""Start the console application.

Run with `python -m scheduler.cli`. The database file is SCHEDULER_DB
(default data/scheduler.duckdb). The session secret is SCHEDULER_SECRET.
A .env file in the project root is loaded when those variables are not already set.

Mail uses SCHEDULER_SMTP_HOST. "console" prints messages. "resend" sends them
through Resend, which needs RESEND_API_KEY and SCHEDULER_SMTP_FROM. When the
host is unset and an API key is present, Resend is used. Otherwise mail is printed.
"""

from __future__ import annotations

import os

from scheduler.application import buildApplication
from scheduler.cli.auth_menu import AuthMenu
from scheduler.cli.cli_app import CLIApp
from scheduler.cli.console_io import ConsoleIO
from scheduler.cli.group_menu import GroupMenu
from scheduler.cli.profile_menu import ProfileMenu
from scheduler.cli.scheduling_menu import SchedulingMenu
from scheduler.cli.session_state import SessionState
from scheduler.infrastructure.duckdb_connection import DuckDBConnection


def buildCli(app, io: ConsoleIO | None = None) -> CLIApp:
    """Give the menus the controllers Application already built."""
    io = io or ConsoleIO()
    session_state = SessionState()
    return CLIApp(
        io,
        session_state,
        AuthMenu(
            io,
            session_state,
            app.authController,
            app.userController,
            app.passwordRecoveryController,
            app.membershipController,
        ),
        ProfileMenu(io, session_state, app.userController, app.authController),
        GroupMenu(
            io,
            session_state,
            app.groupController,
            app.membershipController,
            app.groupFileController,
        ),
        SchedulingMenu(
            io,
            session_state,
            app.schedulingController,
            app.meetingController,
            app.groupController,
            app.membershipController,
        ),
        app.authController,
    )


def _loadEnvFile() -> None:
    """Read KEY=VALUE lines from the project .env. Existing variables win."""
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def _mailHost() -> str:
    """Pick console, Resend, or an SMTP host. An explicit host always wins."""
    chosen = os.environ.get("SCHEDULER_SMTP_HOST")
    if chosen:
        return chosen
    if os.environ.get("RESEND_API_KEY") or os.environ.get("SCHEDULER_RESEND_API_KEY"):
        return "resend"
    return "console"


def main() -> None:
    _loadEnvFile()
    secret = os.environ.get("SCHEDULER_SECRET", "dev-secret")
    db_path = os.environ.get("SCHEDULER_DB", os.path.join("data", "scheduler.duckdb"))
    directory = os.path.dirname(db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    mail_host = _mailHost()
    if mail_host == "resend" and not os.environ.get("SCHEDULER_SMTP_FROM"):
        print(
            "Resend is on, but SCHEDULER_SMTP_FROM is not set. "
            "Emails fail until that sender is an address on a verified domain."
        )
    app = buildApplication(DuckDBConnection(db_path), secret, mailHost=mail_host)
    app.startReminderLoop()
    try:
        buildCli(app).run()
    finally:
        app.close()
