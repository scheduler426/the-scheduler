"""Turns a controller Response into text a menu can print."""

from __future__ import annotations

from scheduler.controllers.response import Response


class SessionExpiredError(Exception):
    """Raised when a controller response indicates an expired or invalid session."""
    ...


def show_result(io, response: Response, success: str = "Done.") -> bool:
    """Print a handler result. Raise SessionExpiredError if the session expired.

    Return True when the status is ok, False for other errors.
    """
    if response.status == Response.UNAUTHENTICATED:
        io.print_output("Your session has expired. Please log in again.")
        raise SessionExpiredError()
    if response.status != Response.OK:
        io.print_output(response.message or response.status)
        return False
    if response.message:
        io.print_output(response.message)
    elif response.data is not None:
        io.print_output(format_data(response.data))
    else:
        io.print_output(success)
    return True


def format_data(data, indent: int = 0) -> str:
    """Render a dict or list on more than one line so a menu can print it."""
    pad = "  " * indent
    if isinstance(data, list):
        if not data:
            return f"{pad}(none)"
        return "\n\n".join(format_data(item, indent) for item in data)
    if isinstance(data, dict):
        lines = []
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.append(format_data(value, indent + 1))
            else:
                lines.append(f"{pad}{key}: {value}")
        return "\n".join(lines)
    return f"{pad}{data}"
