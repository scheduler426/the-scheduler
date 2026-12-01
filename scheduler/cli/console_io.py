from __future__ import annotations

from datetime import datetime
import getpass


class ConsoleIO:
    def print_output(self, message: str) -> None:
        print(f"\n{message}")

    def prompt_string(self, label: str) -> str:
        return input(f"{label}: ").strip()

    def prompt_int(self, label: str) -> int:
        while True:
            raw_value = input(f"{label}: ").strip()
            try:
                return int(raw_value)
            except ValueError:
                print("Invalid input. Please enter a valid integer.")

    def prompt_optional_int(self, label: str) -> int | None:
        while True:
            raw_value = input(f"{label} (or press Enter to cancel): ").strip()
            if not raw_value:
                return None
            try:
                return int(raw_value)
            except ValueError:
                print("Invalid input. Please enter a valid integer or press Enter to cancel.")

    def prompt_password(self, label: str) -> str:
        return getpass.getpass(f"{label}: ").strip()

    def prompt_date_time(self, label: str) -> datetime:
        while True:
            raw_value = input(f"{label} (YYYY-MM-DD HH:MM): ").strip()
            try:
                return datetime.strptime(raw_value, "%Y-%m-%d %H:%M")
            except ValueError:
                print("Invalid format. Please use YYYY-MM-DD HH:MM.")

    def prompt_optional_date_time(self, label: str) -> datetime | None:
        while True:
            raw_value = input(f"{label} (YYYY-MM-DD HH:MM, or press Enter to cancel): ").strip()
            if not raw_value:
                return None
            try:
                return datetime.strptime(raw_value, "%Y-%m-%d %H:%M")
            except ValueError:
                print("Invalid format. Please use YYYY-MM-DD HH:MM or press Enter to cancel.")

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
