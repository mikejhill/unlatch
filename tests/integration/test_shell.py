"""Integration tests: Explorer menu registration in a disposable registry key."""

from __future__ import annotations

import uuid
import winreg
from collections.abc import Iterator
from pathlib import Path

import pytest

from unlatch.exceptions import PlatformError
from unlatch.native.shell import LOCATIONS, MENU_TEXT, ShellIntegration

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
            assert f'-m unlatch gui "{location.argument}"' in command, command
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

    def test_uninstall_refuses_key_with_foreign_subkeys(self, root: str) -> None:
        """A verb key holding unexpected subkeys is reported, not wiped."""
        shell = ShellIntegration(root)
        shell.install()
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\*\shell\Unlatch\extra")

        with pytest.raises(PlatformError, match="Could not remove"):
            shell.uninstall()

    def test_install_reports_unwritable_root(self) -> None:
        """A root that cannot be written raises PlatformError."""
        shell = ShellIntegration("\\")

        with pytest.raises(PlatformError, match="Could not write"):
            shell.install()
