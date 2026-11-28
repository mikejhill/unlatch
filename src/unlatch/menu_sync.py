"""Keep the Explorer menu entry registered without a separate install step.

Python installers (``uv tool``, ``pip``) cannot run code when a package is
installed, upgraded, or removed. Unlatch instead checks the entry whenever it
starts: the first run registers it, and a later run after an upgrade (or a
move to another environment) rewrites it to point at the current launcher.
``unlatch shell uninstall`` records an opt-out that later runs respect, and
``unlatch shell install`` clears it.
"""

from __future__ import annotations

import json
import logging
import os
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from unlatch.exceptions import AppError

logger = logging.getLogger(__name__)

DISABLE_ENV = "UNLATCH_NO_SHELL_SYNC"


class MenuPreference(StrEnum):
    """Whether Unlatch keeps the Explorer entry registered."""

    AUTO = "auto"
    OFF = "off"


class SyncedShell(Protocol):
    """The parts of the shell integration that syncing needs."""

    def is_current(self) -> bool:
        """True when the registered entry matches this version."""
        ...

    def install(self) -> None:
        """Register or refresh the entry."""
        ...


class PreferenceStore:
    r"""The user's menu preference in ``%APPDATA%\Unlatch\settings.json``."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path if path is not None else self.default_path()

    @staticmethod
    def default_path() -> Path:
        """Where the settings live for this user."""
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "Unlatch" / "settings.json"

    def load(self) -> MenuPreference:
        """The saved preference; unreadable or missing settings mean AUTO."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return MenuPreference.AUTO
        value = data.get("explorer_menu") if isinstance(data, dict) else None
        try:
            return MenuPreference(value)
        except ValueError:
            return MenuPreference.AUTO

    def save(self, preference: MenuPreference) -> None:
        """Record the preference, keeping any other settings."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data["explorer_menu"] = preference.value
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")


class MenuSync:
    """Register or refresh the entry on start-up, unless the user opted out."""

    def __init__(self, shell: SyncedShell, store: PreferenceStore) -> None:
        self._shell = shell
        self._store = store

    def sync(self) -> bool:
        """Bring the entry up to date; True if it was written.

        Never raises: a failure is logged and start-up continues.
        """
        if os.environ.get(DISABLE_ENV, "") != "":
            return False
        try:
            if self._store.load() is MenuPreference.OFF or self._shell.is_current():
                return False
            self._shell.install()
        except (AppError, OSError) as err:
            logger.warning("Could not update the Explorer menu entry: %s", err)
            return False
        logger.info("Registered the Explorer menu entry")
        return True
