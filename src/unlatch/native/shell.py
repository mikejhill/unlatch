"""Add, refresh, or remove the Explorer context menu entry for the current user."""

from __future__ import annotations

import logging
import subprocess
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path

from unlatch.exceptions import PlatformError
from unlatch.native.elevation import Elevation

logger = logging.getLogger(__name__)

VERB = "Unlatch"
# Windows menu convention: a short verb phrase naming the app, no punctuation
MENU_TEXT = "Check locks with Unlatch"
_CLASSES = r"Software\Classes"


@dataclass(frozen=True, slots=True)
class MenuLocation:
    """One Explorer object type that gets the menu entry."""

    key: str
    argument: str


LOCATIONS = (
    MenuLocation(r"*\shell", "%1"),
    MenuLocation(r"Directory\shell", "%1"),
    MenuLocation(r"Directory\Background\shell", "%V"),
    MenuLocation(r"Drive\shell", "%1"),
)


class ShellIntegration:
    """Per-user registry entries for the Explorer context menu (no admin needed)."""

    def __init__(
        self,
        root: str = _CLASSES,
        icon: Path | None = None,
        launcher: Path | None = None,
        *,
        find_launcher: bool = True,
    ) -> None:
        self._root = root
        self._icon = icon
        if launcher is None and find_launcher:
            launcher = self.default_launcher()
        self._launcher = launcher

    @staticmethod
    def default_launcher() -> Path | None:
        """The ``unlatch-gui.exe`` of this environment, if it has one.

        Its path stays the same across ``uv tool upgrade``, unlike the
        interpreter's, and it starts without a console window.
        """
        launcher = Path(sys.executable).with_name("unlatch-gui.exe")
        return launcher if launcher.is_file() else None

    def command(self, location: MenuLocation) -> str:
        """The command line Explorer runs for one location."""
        argument = f'"{location.argument}"'
        if self._launcher is not None:
            return subprocess.list2cmdline([str(self._launcher)]) + f" {argument}"
        program, _ = Elevation.gui_command([])
        return f'"{program}" -m unlatch gui {argument}'

    def install(self) -> None:
        """Create or update the menu entry for files, folders, and drives.

        Raises:
            PlatformError: The registry could not be written.
        """
        for location in LOCATIONS:
            verb_key = self._verb_key(location)
            try:
                with winreg.CreateKeyEx(
                    winreg.HKEY_CURRENT_USER, verb_key, 0, winreg.KEY_WRITE
                ) as key:
                    winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, MENU_TEXT)
                    winreg.SetValueEx(
                        key, "MultiSelectModel", 0, winreg.REG_SZ, "Player"
                    )
                    if self._icon is not None:
                        winreg.SetValueEx(
                            key, "Icon", 0, winreg.REG_SZ, str(self._icon)
                        )
                with winreg.CreateKeyEx(
                    winreg.HKEY_CURRENT_USER,
                    verb_key + r"\command",
                    0,
                    winreg.KEY_WRITE,
                ) as key:
                    winreg.SetValueEx(key, "", 0, winreg.REG_SZ, self.command(location))
            except OSError as err:
                raise PlatformError(f"Could not write {verb_key}: {err}") from err
        logger.info("Installed the Explorer menu entry under HKCU\\%s", self._root)

    def uninstall(self) -> None:
        """Remove the menu entry; succeeds when it is already absent."""
        for location in LOCATIONS:
            verb_key = self._verb_key(location)
            for key in (verb_key + r"\command", verb_key):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
                except FileNotFoundError:
                    continue
                except OSError as err:
                    raise PlatformError(f"Could not remove {key}: {err}") from err
        logger.info("Removed the Explorer menu entry")

    def installed_command(self, location: MenuLocation) -> str | None:
        """Return the registered command for one location, or None."""
        return self._read(self._verb_key(location) + r"\command", "")

    def installed_text(self, location: MenuLocation) -> str | None:
        """Return the registered menu text for one location, or None."""
        return self._read(self._verb_key(location), "MUIVerb")

    def is_installed(self) -> bool:
        """True when every location has the menu entry."""
        return all(self.installed_command(location) for location in LOCATIONS)

    def is_current(self) -> bool:
        """True when every location has exactly this version's entry."""
        return all(
            self.installed_command(location) == self.command(location)
            and self.installed_text(location) == MENU_TEXT
            for location in LOCATIONS
        )

    def _read(self, key_path: str, name: str) -> str | None:
        """Read one string value, or None when the key or value is missing."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
        return str(value)

    def _verb_key(self, location: MenuLocation) -> str:
        """Registry path of the verb key for one location."""
        return rf"{self._root}\{location.key}\{VERB}"
