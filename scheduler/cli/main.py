"""Start the console application.

Run with `python -m scheduler.cli`. The database file is SCHEDULER_DB
(default data/scheduler.duckdb). The session secret is SCHEDULER_SECRET.
Mail uses SCHEDULER_SMTP_HOST, and "console" prints messages instead of sending them.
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


def main() -> None:
    secret = os.environ.get("SCHEDULER_SECRET", "dev-secret")
    db_path = os.environ.get("SCHEDULER_DB", os.path.join("data", "scheduler.duckdb"))
    directory = os.path.dirname(db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    mail_host = os.environ.get("SCHEDULER_SMTP_HOST", "console")
    app = buildApplication(DuckDBConnection(db_path), secret, mailHost=mail_host)
    app.startReminderLoop()
    try:
        buildCli(app).run()
    finally:
        app.close()
