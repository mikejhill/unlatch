"""Add, update, or remove the Explorer context menu entry for the current user.

Nothing here runs on its own: the menu changes only through the explicit
``unlatch shell install`` and ``unlatch shell uninstall`` commands.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path

from unlatch.cli import MENU_LABEL
from unlatch.commands import ShellStatus
from unlatch.exceptions import PlatformError
from unlatch.native.elevation import Elevation

logger = logging.getLogger(__name__)

VERB = "Unlatch"
MENU_TEXT = MENU_LABEL
_CLASSES = r"Software\Classes"


@dataclass(frozen=True, slots=True)
class MenuLocation:
    """One Explorer object type that gets the menu entry."""

    key: str
    argument: str

    @property
    def verb_key(self) -> str:
        """The verb's key, relative to the classes root."""
        return rf"{self.key}\{VERB}"


LOCATIONS = (
    MenuLocation(r"*\shell", "%1"),
    MenuLocation(r"Directory\shell", "%1"),
    MenuLocation(r"Directory\Background\shell", "%V"),
    MenuLocation(r"Drive\shell", "%1"),
)

# Every verb key any released version has written, relative to the classes
# root. Append when a location or verb name changes, and never remove an
# entry: install and uninstall use this list to clear stale menu items.
HISTORIC_KEYS: tuple[str, ...] = (
    r"*\shell\Unlatch",  # 0.1.0+
    r"Directory\shell\Unlatch",  # 0.1.0+
    r"Directory\Background\shell\Unlatch",  # 0.1.0+
    r"Drive\shell\Unlatch",  # 0.1.0+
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
        historic: tuple[str, ...] = HISTORIC_KEYS,
    ) -> None:
        self._root = root
        self._icon = icon
        if launcher is None and find_launcher:
            launcher = self.default_launcher()
        self._launcher = launcher
        self._historic = historic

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

    def install(self) -> tuple[str, ...]:
        """Write the current entry, first removing stale ones from older versions.

        Raises:
            PlatformError: The registry could not be written.
        """
        current = {location.verb_key for location in LOCATIONS}
        stale = tuple(key for key in self._present() if key not in current)
        for key in stale:
            self._delete_tree(self._full(key))
        for location in LOCATIONS:
            self._write(location)
        logger.info("Installed the Explorer menu entry under HKCU\\%s", self._root)
        return stale

    def uninstall(self) -> tuple[str, ...]:
        """Remove every entry any version wrote; return the keys removed.

        Raises:
            PlatformError: A key exists but could not be removed.
        """
        removed = self._present()
        for key in removed:
            self._delete_tree(self._full(key))
        logger.info("Removed %d Explorer menu keys", len(removed))
        return removed

    def status(self) -> ShellStatus:
        """Whether the entry is present, current, and free of stale leftovers."""
        current_keys = {location.verb_key for location in LOCATIONS}
        installed = all(self.installed_command(loc) for loc in LOCATIONS)
        stale = tuple(key for key in self._present() if key not in current_keys)
        return ShellStatus(installed, installed and self.is_current(), stale)

    def installed_command(self, location: MenuLocation) -> str | None:
        """Return the registered command for one location, or None."""
        return self._read(self._full(location.verb_key) + r"\command", "")

    def installed_text(self, location: MenuLocation) -> str | None:
        """Return the registered menu text for one location, or None."""
        return self._read(self._full(location.verb_key), "MUIVerb")

    def is_installed(self) -> bool:
        """True when every location has the menu entry."""
        return self.status().installed

    def is_current(self) -> bool:
        """True when every location has exactly this version's entry."""
        return all(
            self.installed_command(location) == self.command(location)
            and self.installed_text(location) == MENU_TEXT
            for location in LOCATIONS
        )

    def _present(self) -> tuple[str, ...]:
        """Known verb keys (current and historic) that exist now."""
        keys = dict.fromkeys(
            [*self._historic, *(location.verb_key for location in LOCATIONS)]
        )
        return tuple(key for key in keys if self._exists(self._full(key)))

    def _write(self, location: MenuLocation) -> None:
        """Create or update one location's verb and command."""
        verb_key = self._full(location.verb_key)
        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, verb_key, 0, winreg.KEY_WRITE
            ) as key:
                winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, MENU_TEXT)
                winreg.SetValueEx(key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
                if self._icon is not None:
                    winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, str(self._icon))
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, verb_key + r"\command", 0, winreg.KEY_WRITE
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, self.command(location))
        except OSError as err:
            raise PlatformError(f"Could not write {verb_key}: {err}") from err

    def _delete_tree(self, key_path: str) -> None:
        """Delete a key and everything under it; a missing key is fine."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                children = []
                while True:
                    try:
                        children.append(winreg.EnumKey(key, len(children)))
                    except OSError:
                        break
        except FileNotFoundError:
            return
        except OSError as err:
            raise PlatformError(f"Could not open {key_path}: {err}") from err
        for child in children:
            self._delete_tree(rf"{key_path}\{child}")
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
        except FileNotFoundError:
            return
        except OSError as err:
            raise PlatformError(f"Could not remove {key_path}: {err}") from err

    @staticmethod
    def _exists(key_path: str) -> bool:
        """True when the key exists."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path):
                return True
        except OSError:
            return False

    @staticmethod
    def _read(key_path: str, name: str) -> str | None:
        """Read one string value, or None when the key or value is missing."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
        return str(value)

    def _full(self, key: str) -> str:
        """A key path under the classes root."""
        return rf"{self._root}\{key}"
