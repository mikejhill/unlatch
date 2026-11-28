"""Tests for keeping the Explorer entry current at start-up."""

from __future__ import annotations

import io
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, identity, spec
from unlatch.__main__ import Application
from unlatch.commands import Services
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import PlatformError
from unlatch.logs import LogSetup
from unlatch.menu_sync import DISABLE_ENV, MenuPreference, MenuSync, PreferenceStore


@dataclass
class FakeShell:
    """A shell entry that is current or not, and may refuse to install."""

    current: bool = False
    refuse: bool = False
    installs: int = 0

    def is_current(self) -> bool:
        """Report the configured state."""
        return self.current

    def install(self) -> None:
        """Count installs or refuse."""
        if self.refuse:
            raise PlatformError("registry is read-only")
        self.installs += 1
        self.current = True


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PreferenceStore:
    """A preference store in a temporary folder, with syncing allowed."""
    monkeypatch.delenv(DISABLE_ENV, raising=False)
    return PreferenceStore(tmp_path / "Unlatch" / "settings.json")


class TestPreferenceStore:
    """Tests for PreferenceStore."""

    def test_missing_file_means_auto(self, store: PreferenceStore) -> None:
        """Without settings, Unlatch manages the entry."""
        assert store.load() is MenuPreference.AUTO

    def test_round_trip_keeps_other_settings(
        self, store: PreferenceStore, tmp_path: Path
    ) -> None:
        """Saving the preference keeps unrelated keys."""
        path = tmp_path / "Unlatch" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"theme": "dark"}', encoding="utf-8")

        store.save(MenuPreference.OFF)

        assert store.load() is MenuPreference.OFF
        assert '"theme": "dark"' in path.read_text(encoding="utf-8")

    @pytest.mark.parametrize(
        "content", ["not json", "[1, 2]", '{"explorer_menu": "sometimes"}']
    )
    def test_unreadable_settings_mean_auto(
        self, store: PreferenceStore, tmp_path: Path, content: str
    ) -> None:
        """Corrupt or unknown settings fall back to AUTO and can be overwritten."""
        path = tmp_path / "Unlatch" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(content, encoding="utf-8")

        loaded = store.load()
        store.save(MenuPreference.OFF)

        assert loaded is MenuPreference.AUTO
        assert store.load() is MenuPreference.OFF

    def test_default_path_is_under_appdata(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Settings live in the roaming application data folder."""
        monkeypatch.setenv("APPDATA", str(tmp_path))

        assert PreferenceStore.default_path() == tmp_path / "Unlatch" / "settings.json"


class TestMenuSync:
    """Tests for MenuSync."""

    def test_first_run_registers(self, store: PreferenceStore) -> None:
        """A missing entry is registered."""
        shell = FakeShell()

        assert MenuSync(shell, store).sync() is True
        assert shell.installs == 1

    def test_current_entry_is_left_alone(self, store: PreferenceStore) -> None:
        """An up-to-date entry is not rewritten."""
        shell = FakeShell(current=True)

        assert MenuSync(shell, store).sync() is False
        assert shell.installs == 0

    def test_opt_out_is_respected(self, store: PreferenceStore) -> None:
        """After shell uninstall, start-up does not add the entry back."""
        store.save(MenuPreference.OFF)
        shell = FakeShell()

        assert MenuSync(shell, store).sync() is False
        assert shell.installs == 0

    def test_environment_switch_disables_sync(
        self, store: PreferenceStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """UNLATCH_NO_SHELL_SYNC turns syncing off (tests, managed machines)."""
        monkeypatch.setenv(DISABLE_ENV, "1")
        shell = FakeShell()

        assert MenuSync(shell, store).sync() is False
        assert shell.installs == 0

    def test_failure_is_logged_not_raised(
        self, store: PreferenceStore, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A registry failure never stops Unlatch from starting."""
        shell = FakeShell(refuse=True)

        with caplog.at_level(logging.WARNING):
            result = MenuSync(shell, store).sync()

        assert result is False
        assert "registry is read-only" in caplog.text


class TestWindowedRun:
    """Regression: the Explorer menu runs under pythonw, without stdout or stderr."""

    def test_runs_without_console_streams(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """With no stdout or stderr, commands still run and logs go to a file."""
        processes = FakeProcesses.of([identity(100)])
        handles = FakeHandles({(100, 0x40): FILE})
        engine = Engine(
            LockFinder(
                [LiveSource(processes, handles)], processes, elevated=lambda: True
            ),
            LockActions(processes, handles),
            lambda: True,
        )

        synced: list[bool] = []
        app = Application(
            Services(lambda: engine, Resolver(), _StatusShell, len),
            sync_menu=lambda: synced.append(True) or True,
        )
        monkeypatch.setattr(sys, "stdout", None)
        monkeypatch.setattr(sys, "stderr", None)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

        code = app.run(["--log-level", "INFO", "check", FILE])
        logging.getLogger("unlatch.test").info("written to the log file")
        for handler in logging.getLogger().handlers:
            handler.flush()

        assert code == 3
        assert synced == [True]
        log = (tmp_path / "Unlatch" / "unlatch.log").read_text(encoding="utf-8")
        assert "written to the log file" in log

    def test_shell_command_does_not_sync_first(self) -> None:
        """Shell commands manage the entry themselves, so start-up sync is skipped."""
        synced: list[bool] = []
        app = Application(
            Services(engine_unused, Resolver(), _StatusShell, len),
            sync_menu=lambda: synced.append(True) or True,
        )
        out = io.StringIO()

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "stdout", out)
            code = app.run(["shell", "status"])

        assert code == 0
        assert synced == []
        assert out.getvalue() == "Explorer menu entry: installed\n"


class Resolver:
    """Resolves absolute Windows paths without touching the disk."""

    def resolve(self, paths: Sequence[str]) -> list[TargetSpec]:
        """One spec per path."""
        return [spec(path) for path in paths]


def engine_unused() -> Engine:
    """An engine factory the test must not call."""
    raise AssertionError("the shell command needs no engine")


class _StatusShell:
    """A shell that reports itself installed."""

    def install(self) -> None:
        """Not used."""

    def uninstall(self) -> None:
        """Not used."""

    def is_installed(self) -> bool:
        """Installed."""
        return True


class TestLogSetup:
    """Tests for LogSetup."""

    def test_console_runs_log_to_stderr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """With a console, diagnostics go to stderr."""
        stream = io.StringIO()
        monkeypatch.setattr(sys, "stderr", stream)

        LogSetup.configure("WARNING")
        logging.getLogger("unlatch.test").warning("visible")

        assert "WARNING unlatch.test: visible" in stream.getvalue()

    def test_reconfiguring_replaces_only_its_own_handler(self) -> None:
        """Configuring twice leaves one Unlatch handler and keeps others."""
        foreign = logging.NullHandler()
        root = logging.getLogger()
        root.addHandler(foreign)
        try:
            LogSetup.configure("INFO")
            LogSetup.configure("INFO")
            handlers = list(root.handlers)
        finally:
            root.removeHandler(foreign)

        assert [h.get_name() for h in handlers].count("unlatch") == 1
        assert foreign in handlers
