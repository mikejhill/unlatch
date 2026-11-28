"""Tests for the Application entry point."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import pytest

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, identity, spec
from unlatch.__main__ import EXIT_INTERRUPTED, Application
from unlatch.commands import Services
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import TargetError


class Resolver:
    """Resolves paths, raising for 'missing' or interrupting for 'ctrl-c'."""

    def resolve(self, paths: Sequence[str]) -> list[TargetSpec]:
        """Return specs, or raise as scripted."""
        if "ctrl-c" in paths:
            raise KeyboardInterrupt
        if "missing" in paths:
            raise TargetError("No such file or folder: missing")
        return [spec(path) for path in paths]


def make_app() -> Application:
    """An application over a fake machine where PID 100 holds FILE."""
    processes = FakeProcesses.of([identity(100)])
    handles = FakeHandles({(100, 0x40): FILE})
    engine = Engine(
        LockFinder([LiveSource(processes, handles)], processes, elevated=lambda: True),
        LockActions(processes, handles),
        lambda: True,
    )
    return Application(
        Services(lambda: engine, Resolver(), lambda: pytest.fail("no shell"), len)
    )


class TestApplication:
    """Tests for Application.run."""

    def test_check_held(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A held path exits 3 and prints the headline on stdout."""
        code = make_app().run(["check", FILE])

        assert code == 3
        assert capsys.readouterr().out == f"{FILE} is held by 1 process.\n"

    def test_app_error_is_logged_and_exits_1(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An expected error exits 1 with its message logged, without a trace."""
        with caplog.at_level(logging.ERROR, logger="unlatch"):
            code = make_app().run(["scan", "missing"])

        assert code == 1
        assert [r.getMessage() for r in caplog.records] == [
            "No such file or folder: missing"
        ]
        assert caplog.records[0].exc_info is None

    def test_interrupt_exits_130(self) -> None:
        """Ctrl+C exits with the conventional 130."""
        assert make_app().run(["scan", "ctrl-c"]) == EXIT_INTERRUPTED

    def test_gui_command_returns_launcher_code(self) -> None:
        """The gui command returns what the window launcher returns."""
        assert make_app().run(["gui", "a", "b"]) == 2

    def test_main_exits_with_run_code(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """main() passes the process arguments to run() and exits with its code."""
        seen: list[list[str]] = []
        monkeypatch.setattr("sys.argv", ["unlatch", "check", FILE])
        monkeypatch.setattr(
            Application, "run", lambda _self, argv: seen.append(list(argv)) or 3
        )

        with pytest.raises(SystemExit) as excinfo:
            Application.main()

        assert excinfo.value.code == 3
        assert seen == [["check", FILE]]

    def test_gui_main_prepends_gui(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """unlatch-gui opens the window on its arguments."""
        seen: list[list[str]] = []
        monkeypatch.setattr("sys.argv", ["unlatch-gui", FILE])
        monkeypatch.setattr(
            Application, "run", lambda _self, argv: seen.append(list(argv)) or 0
        )

        with pytest.raises(SystemExit):
            Application.gui_main()

        assert seen == [["gui", FILE]]

    def test_icon_is_packaged(self) -> None:
        """The Windows icon ships inside the package."""
        icon = Application.icon_path()

        assert icon.name == "unlatch.ico"
        assert icon.read_bytes()[:4] == b"\x00\x00\x01\x00"

    def test_default_services_are_lazy(self) -> None:
        """Default services build nothing Windows-specific until used."""
        services = Application.default_services()

        assert callable(services.engine)
        assert callable(services.shell)
        assert callable(services.gui)
