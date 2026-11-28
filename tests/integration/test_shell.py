"""Integration tests: Explorer menu registration in a disposable registry key."""

from __future__ import annotations

import uuid
import winreg
from collections.abc import Iterator
from pathlib import Path

import pytest

from unlatch.commands import ShellStatus
from unlatch.exceptions import PlatformError
from unlatch.native.shell import (
    HISTORIC_KEYS,
    LOCATIONS,
    MENU_TEXT,
    ShellIntegration,
)

TEST_ROOT = r"Software\UnlatchTests"


def delete_tree(key: str) -> None:
    """Delete a registry key and everything under it."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            children = []
            index = 0
            while True:
                try:
                    children.append(winreg.EnumKey(handle, index))
                except OSError:
                    break
                index += 1
    except FileNotFoundError:
        return
    for child in children:
        delete_tree(rf"{key}\{child}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


@pytest.fixture
def root() -> Iterator[str]:
    """A unique registry root under HKCU that is removed afterwards."""
    key = rf"{TEST_ROOT}\{uuid.uuid4().hex}\Classes"
    yield key
    delete_tree(TEST_ROOT)


class TestShellIntegration:
    """Tests for ShellIntegration."""

    def test_install_registers_every_location(self, root: str) -> None:
        """Files, folders, folder backgrounds, and drives all get the entry."""
        shell = ShellIntegration(root, icon=Path(r"C:\icons\unlatch.ico"))

        shell.install()

        assert shell.is_installed() is True
        for location in LOCATIONS:
            command = shell.installed_command(location)
            assert command is not None, location
            assert command.endswith(f'unlatch-gui.exe "{location.argument}"'), command
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"{root}\*\shell\Unlatch"
        ) as key:
            assert winreg.QueryValueEx(key, "MUIVerb")[0] == MENU_TEXT
            assert winreg.QueryValueEx(key, "MultiSelectModel")[0] == "Player"
            assert winreg.QueryValueEx(key, "Icon")[0] == r"C:\icons\unlatch.ico"

    def test_install_is_idempotent(self, root: str) -> None:
        """Installing twice leaves one working entry."""
        shell = ShellIntegration(root)

        shell.install()
        shell.install()

        assert shell.is_installed() is True

    def test_uninstall_removes_entry(self, root: str) -> None:
        """Uninstalling removes every location."""
        shell = ShellIntegration(root)
        shell.install()

        shell.uninstall()

        assert shell.is_installed() is False
        assert all(shell.installed_command(loc) is None for loc in LOCATIONS)

    def test_uninstall_when_absent_succeeds(self, root: str) -> None:
        """Removing an entry that is not there is not an error."""
        ShellIntegration(root).uninstall()

    def test_partial_install_is_not_installed(self, root: str) -> None:
        """A missing location means the entry is not fully installed."""
        shell = ShellIntegration(root)
        shell.install()
        delete_tree(rf"{root}\Drive\shell\Unlatch")

        assert shell.is_installed() is False

    def test_uninstall_removes_whole_verb_tree(self, root: str) -> None:
        """Uninstall removes Unlatch's keys even if they gained subkeys."""
        shell = ShellIntegration(root)
        shell.install()
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\*\shell\Unlatch\extra")

        removed = shell.uninstall()

        assert len(removed) == len(LOCATIONS)
        assert shell.status().installed is False

    def test_install_reports_unwritable_root(self) -> None:
        """A root that cannot be written raises PlatformError."""
        shell = ShellIntegration("\\")

        with pytest.raises(PlatformError, match="Could not write"):
            shell.install()


class TestCurrentEntry:
    """The entry is recognized as current only when it matches this version."""

    def test_launcher_runs_without_a_console(self, root: str) -> None:
        """The command starts unlatch-gui.exe from this environment."""
        shell = ShellIntegration(root)

        command = shell.command(LOCATIONS[0])

        launcher = ShellIntegration.default_launcher()
        assert launcher is not None, "the dev environment installs unlatch-gui.exe"
        assert command == f'{launcher} "%1"'

    def test_interpreter_fallback_without_launcher(self, root: str) -> None:
        """Without a launcher, the windowed interpreter runs the module."""
        shell = ShellIntegration(root, find_launcher=False)

        command = shell.command(LOCATIONS[2])

        assert command.endswith('-m unlatch gui "%V"'), command
        assert "pythonw.exe" in command.casefold() or "python.exe" in command.casefold()

    def test_is_current_after_install(self, root: str) -> None:
        """A fresh install is current."""
        shell = ShellIntegration(root)

        before = shell.is_current()
        shell.install()

        assert before is False
        assert shell.is_current() is True

    def test_outdated_command_is_not_current(self, root: str) -> None:
        """An entry left by another version or environment needs a refresh."""
        old = ShellIntegration(root, launcher=Path(r"C:\old\unlatch-gui.exe"))
        old.install()

        assert ShellIntegration(root).is_current() is False

    def test_outdated_label_is_not_current(self, root: str) -> None:
        """An entry with the previous menu text needs a refresh."""
        shell = ShellIntegration(root)
        shell.install()
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            rf"{root}\Drive\shell\Unlatch",
            0,
            winreg.KEY_WRITE,
        ) as key:
            winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, "What's holding this?")

        assert shell.is_current() is False

    def test_label_follows_menu_conventions(self) -> None:
        """The label is a short verb phrase with the app name, without punctuation."""
        assert MENU_TEXT == "Check locks with Unlatch"
        assert not MENU_TEXT.endswith(("?", ".", "…"))


class TestHistoricEntries:
    """Uninstall and install always clear entries written by older versions."""

    OLD_KEY = r"Folder\shell\UnlatchLegacy"

    def write_old_entry(self, root: str) -> None:
        """Simulate a menu key that an older version wrote elsewhere."""
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\{self.OLD_KEY}\command")

    def shell(self, root: str) -> ShellIntegration:
        """An integration that knows the old key as historic."""
        return ShellIntegration(root, historic=(*HISTORIC_KEYS, self.OLD_KEY))

    def test_uninstall_removes_historic_entries(self, root: str) -> None:
        """Entries from older versions go away with uninstall."""
        self.write_old_entry(root)
        shell = self.shell(root)

        removed = shell.uninstall()

        assert removed == (self.OLD_KEY,)
        assert shell.status() == ShellStatus(installed=False, current=False)

    def test_install_replaces_historic_entries(self, root: str) -> None:
        """Install clears old entries and writes the current one."""
        self.write_old_entry(root)
        shell = self.shell(root)

        stale = shell.install()

        assert stale == (self.OLD_KEY,)
        assert shell.status() == ShellStatus(installed=True, current=True)

    def test_status_reports_historic_entries(self, root: str) -> None:
        """Status lists leftovers so the user knows to clean up."""
        self.write_old_entry(root)

        assert self.shell(root).status().stale == (self.OLD_KEY,)

    def test_every_current_key_is_recorded_as_historic(self) -> None:
        """A location or verb change must append its key to HISTORIC_KEYS."""
        current = {location.verb_key for location in LOCATIONS}

        assert current <= set(HISTORIC_KEYS), current - set(HISTORIC_KEYS)
