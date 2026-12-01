from __future__ import annotations


class SessionState:
    def __init__(self) -> None:
        self._current_token: str | None = None
        self._active_group_id: int | None = None
        self._active_group_name: str | None = None

    def set_token(self, token: str) -> None:
        self._current_token = token

    def get_token(self) -> str:
        if not self._current_token:
            raise ValueError("No active session token.")
        return self._current_token

    def clear(self) -> None:
        self._current_token = None
        self._active_group_id = None
        self._active_group_name = None

    def is_authenticated(self) -> bool:
        return self._current_token is not None

    def get_active_group_id(self) -> int | None:
        return self._active_group_id

    def get_active_group_name(self) -> str | None:
        return self._active_group_name

    def set_active_group_id(self, group_id: int | None, group_name: str | None = None) -> None:
        self._active_group_id = group_id
        self._active_group_name = group_name if group_id is not None else None
