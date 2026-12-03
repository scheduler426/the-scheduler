from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import getpass
from typing import TypeVar

T = TypeVar("T")


class ConsoleIO:
    def print_output(self, message: str) -> None:
        print(f"\n{message}")

    def prompt_string(self, label: str) -> str:
        return input(f"{label}: ").strip()

    def prompt_int(self, label: str) -> int:
        return self._retry(lambda: input(f"{label}: ").strip(), self._parse_int)

    def prompt_optional_int(self, label: str, validate: Callable[[int], None] | None = None) -> int | None:
        def check(raw_value: str) -> int:
            try:
                value = int(raw_value)
            except ValueError:
                raise ValueError(
                    "Invalid input. Please enter a valid integer or press Enter to cancel."
                ) from None
            if validate is not None:
                validate(value)
            return value

        return self._retry(
            lambda: input(f"{label} (or press Enter to cancel): ").strip(),
            check,
            allow_empty=True,
        )

    def prompt_optional_email(self, label: str, validate: Callable[[str], T]) -> T | None:
        return self._retry(
            lambda: input(f"{label} (or press Enter to cancel): ").strip(),
            validate,
            allow_empty=True,
        )

    def prompt_password(self, label: str) -> str:
        return getpass.getpass(f"{label}: ").strip()

    def prompt_date_time(self, label: str) -> datetime:
        return self._retry(
            lambda: input(f"{label} (YYYY-MM-DD HH:MM): ").strip(),
            self._parse_date_time,
        )

    def prompt_optional_date_time(
        self,
        label: str,
        validate: Callable[[datetime], None] | None = None,
    ) -> datetime | None:
        def check(raw_value: str) -> datetime:
            try:
                value = datetime.strptime(raw_value, "%Y-%m-%d %H:%M")
            except ValueError:
                raise ValueError(
                    "Invalid format. Please use YYYY-MM-DD HH:MM or press Enter to cancel."
                ) from None
            if validate is not None:
                validate(value)
            return value

        return self._retry(
            lambda: input(f"{label} (YYYY-MM-DD HH:MM, or press Enter to cancel): ").strip(),
            check,
            allow_empty=True,
        )

    def prompt_until_valid(
        self,
        label: str,
        validate: Callable[[str], T],
        *,
        secret: bool = False,
        allow_empty: bool = False,
    ) -> T | None:
        """Ask until validate accepts the entry. A rejection repeats this prompt only.

        validate receives the stripped text and returns the value to keep.
        ValueError is printed and the same prompt is shown again. A blank
        entry returns None when allow_empty is set, and validate is not called.
        """

        def read() -> str:
            if secret:
                return getpass.getpass(f"{label}: ").strip()
            return input(f"{label}: ").strip()

        return self._retry(read, validate, allow_empty=allow_empty)

    def prompt_choice(self, options: list[str]) -> int:
        print()
        for idx, option in enumerate(options, start=1):
            print(f"  [{idx}] {option}")
        print()
        while True:
            choice = self.prompt_int("Select an option")
            if 1 <= choice <= len(options):
                return choice
            print(f"Please select a number between 1 and {len(options)}.")

    def _retry(
        self,
        read: Callable[[], str],
        validate: Callable[[str], T],
        *,
        allow_empty: bool = False,
    ) -> T | None:
        while True:
            raw_value = read()
            if allow_empty and raw_value == "":
                return None
            try:
                return validate(raw_value)
            except ValueError as error:
                print(error)

    @staticmethod
    def _parse_int(raw_value: str) -> int:
        try:
            return int(raw_value)
        except ValueError:
            raise ValueError("Invalid input. Please enter a valid integer.") from None

    @staticmethod
    def _parse_date_time(raw_value: str) -> datetime:
        try:
            return datetime.strptime(raw_value, "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("Invalid format. Please use YYYY-MM-DD HH:MM.") from None
