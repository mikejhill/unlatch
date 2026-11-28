"""Tests for CLI command execution against a fake engine."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, identity, spec
from unlatch.cli import Command, Settings, ShellAction
from unlatch.commands import (
    EXIT_ERROR,
    EXIT_HELD,
    EXIT_OK,
    CommandRunner,
    Services,
    ShellStatus,
)
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import AppError, TargetError


class FakeResolver:
    """Resolves absolute paths; ``missing`` names a path that does not exist."""

    def resolve(self, paths: Sequence[str]) -> list[TargetSpec]:
        """Return specs or raise for the missing path."""
        if "missing" in paths:
            raise TargetError("No such file or folder: missing")
        return [spec(path) for path in paths]


@dataclass
class FakeShell:
    """An Explorer integration whose state the test sets."""

    installed: bool = False
    current: bool = True
    stale: tuple[str, ...] = ()

    def install(self) -> tuple[str, ...]:
        """Mark installed and current; report stale keys removed."""
        removed, self.stale = self.stale, ()
        self.installed, self.current = True, True
        return removed

    def uninstall(self) -> tuple[str, ...]:
        """Mark uninstalled; report what was there."""
        removed = (("current",) if self.installed else ()) + self.stale
        self.installed, self.stale = False, ()
        return removed

    def status(self) -> ShellStatus:
        """Report the configured state."""
        return ShellStatus(self.installed, self.installed and self.current, self.stale)


@dataclass
class World:
    """A fake machine and the runner wired to it."""

    processes: FakeProcesses
    handles: FakeHandles
    shell: FakeShell
    gui_calls: list[tuple[str, ...]]
    out: io.StringIO
    answers: list[str]

    def runner(self) -> CommandRunner:
        """Build a runner whose prompts consume ``answers``."""
        source = LiveSource(self.processes, self.handles, {200: FILE})
        engine = Engine(
            LockFinder([source], self.processes, elevated=lambda: True),
            LockActions(self.processes, self.handles),
            lambda: True,
        )

        def gui(paths: Sequence[str]) -> int:
            self.gui_calls.append(tuple(paths))
            return 0

        def prompt(question: str) -> str:
            self.out.write(question)
            if not self.answers:
                raise EOFError
            return self.answers.pop(0)

        services = Services(lambda: engine, FakeResolver(), lambda: self.shell, gui)
        return CommandRunner(services, self.out, prompt)

    def run(
        self,
        command: Command,
        *paths: str,
        as_json: bool = False,
        assume_yes: bool = False,
        shell_action: ShellAction | None = None,
    ) -> int:
        """Run one command."""
        settings = Settings(
            command,
            paths,
            as_json=as_json,
            assume_yes=assume_yes,
            shell_action=shell_action,
        )
        return self.runner().run(settings)


@pytest.fixture
def world() -> World:
    """PID 100 holds the file through a handle; PID 200 loads it as a module."""
    processes = FakeProcesses.of([identity(100), identity(200, "host.exe")])
    handles = FakeHandles({(100, 0x40): FILE})
    return World(processes, handles, FakeShell(), [], io.StringIO(), [])


class TestScanAndCheck:
    """Tests for scan and check."""

    def test_scan_prints_text_report(self, world: World) -> None:
        """Scan prints the headline and each holding process."""
        code = world.run(Command.SCAN, FILE)

        text = world.out.getvalue()
        assert code == EXIT_OK
        assert text.startswith(f"{FILE} is held by 2 processes.")
        assert "host.exe (PID 200" in text
        assert "Loaded module" in text

    def test_scan_json(self, world: World) -> None:
        """Scan --json prints a parseable report."""
        world.run(Command.SCAN, FILE, as_json=True)

        data = json.loads(world.out.getvalue())
        assert [p["pid"] for p in data["processes"]] == [100, 200]

    def test_check_held_returns_3(self, world: World) -> None:
        """Check exits 3 when something holds the path."""
        assert world.run(Command.CHECK, FILE) == EXIT_HELD

    def test_check_free_returns_0(self, world: World) -> None:
        """Check exits 0 when nothing holds the path."""
        code = world.run(Command.CHECK, r"C:\free.txt")

        assert code == EXIT_OK
        assert world.out.getvalue() == "Nothing is holding C:\\free.txt.\n"

    def test_missing_path_raises_app_error(self, world: World) -> None:
        """A path that does not exist surfaces as a TargetError."""
        with pytest.raises(TargetError, match="missing"):
            world.run(Command.SCAN, "missing")


class TestKill:
    """Tests for kill."""

    def test_yes_ends_every_holder_and_verifies(self, world: World) -> None:
        """Kill --yes ends both processes and confirms the path is free."""
        code = world.run(Command.KILL, FILE, assume_yes=True)

        assert code == EXIT_OK
        assert sorted(world.processes.terminated) == [100, 200]
        assert world.out.getvalue().endswith(f"Nothing is holding {FILE}.\n")

    def test_confirmed_by_prompt(self, world: World) -> None:
        """Answering y at the prompt proceeds."""
        world.answers.append(" Y ")

        code = world.run(Command.KILL, FILE)

        assert code == EXIT_OK
        assert "End 2 processes? Unsaved work in them will be lost." in (
            world.out.getvalue()
        )

    def test_singular_prompt(self, world: World) -> None:
        """With one holder, the prompt uses the singular."""
        del world.processes.running[200]
        world.answers.append("y")

        world.run(Command.KILL, FILE)

        assert "End 1 process? Unsaved work in it will be lost." in world.out.getvalue()

    @pytest.mark.parametrize("answer", ["", "n", "nope"])
    def test_declined_changes_nothing(self, world: World, answer: str) -> None:
        """Anything but yes leaves every process running."""
        world.answers.append(answer)

        code = world.run(Command.KILL, FILE)

        assert code == EXIT_ERROR
        assert world.processes.terminated == []
        assert world.out.getvalue().endswith("Nothing was changed.\n")

    def test_closed_stdin_requires_yes(self, world: World) -> None:
        """Without a terminal to ask, kill refuses and explains --yes."""
        with pytest.raises(AppError, match="pass --yes"):
            world.run(Command.KILL, FILE)

        assert world.processes.terminated == []

    def test_free_path_needs_no_confirmation(self, world: World) -> None:
        """Kill on a free path reports it and succeeds without asking."""
        code = world.run(Command.KILL, r"C:\free.txt")

        assert code == EXIT_OK
        assert "?" not in world.out.getvalue()

    def test_refused_termination_returns_error(self, world: World) -> None:
        """A process Windows will not end makes kill fail and say so."""
        world.processes.refuse = {200}

        code = world.run(Command.KILL, FILE, assume_yes=True)

        text = world.out.getvalue()
        assert code == EXIT_ERROR
        assert "Failed: host.exe (PID 200" in text
        assert text.endswith(f"{FILE} is held by 1 process.\n")


class TestRelease:
    """Tests for release."""

    def test_closes_handles_but_cannot_free_modules(self, world: World) -> None:
        """Release closes PID 100's handle; the module holder remains."""
        code = world.run(Command.RELEASE, FILE, assume_yes=True)

        assert world.handles.closed == [(100, 0x40)]
        assert world.processes.terminated == []
        assert code == EXIT_ERROR
        assert "Released: app.exe (PID 100" in world.out.getvalue()

    def test_frees_when_only_handles_hold(self, world: World) -> None:
        """With only handle holders, release frees the path."""
        del world.processes.running[200]

        code = world.run(Command.RELEASE, FILE, assume_yes=True)

        assert code == EXIT_OK

    def test_prompt_warns_about_misbehavior(self, world: World) -> None:
        """The release prompt warns that the program may crash."""
        world.answers.append("n")

        world.run(Command.RELEASE, FILE)

        assert "may misbehave or crash" in world.out.getvalue()

    def test_failed_release_is_reported(self, world: World) -> None:
        """A handle Windows will not close is listed as a failure."""
        world.handles.refuse = True
        del world.processes.running[200]

        code = world.run(Command.RELEASE, FILE, assume_yes=True)

        assert code == EXIT_ERROR
        assert "Failed: app.exe (PID 100" in world.out.getvalue()

    def test_module_only_holder_is_not_releasable(self, world: World) -> None:
        """When only modules hold the path, release explains and fails."""
        world.handles.names.clear()

        code = world.run(Command.RELEASE, FILE, assume_yes=True)

        assert code == EXIT_ERROR
        assert world.out.getvalue().startswith(f"{FILE} is held by 1 process.")


class TestShellAndGui:
    """Tests for shell and gui."""

    def test_install_then_status(self, world: World) -> None:
        """Install adds the entry and status reports it."""
        world.run(Command.SHELL, shell_action=ShellAction.INSTALL)
        world.run(Command.SHELL, shell_action=ShellAction.STATUS)

        assert world.shell.installed is True
        assert world.out.getvalue() == (
            "Added 'Check locks with Unlatch' to the Explorer menu.\n"
            "Explorer menu entry: installed\n"
        )

    def test_install_reports_stale_entries_removed(self, world: World) -> None:
        """Install says how many leftover entries from older versions it removed."""
        world.shell.stale = ("old-a", "old-b")

        world.run(Command.SHELL, shell_action=ShellAction.INSTALL)

        assert world.out.getvalue().endswith(
            "Removed 2 entries left by older versions.\n"
        )

    def test_uninstall(self, world: World) -> None:
        """Uninstall removes the entry."""
        world.shell.installed = True

        world.run(Command.SHELL, shell_action=ShellAction.UNINSTALL)

        assert world.shell.installed is False
        assert world.out.getvalue() == "Removed the Explorer menu entry.\n"

    def test_uninstall_when_absent(self, world: World) -> None:
        """Uninstall with nothing to remove says so."""
        world.run(Command.SHELL, shell_action=ShellAction.UNINSTALL)

        assert world.out.getvalue() == "The Explorer menu entry was not installed.\n"

    def test_status_not_installed_says_how_to_add(self, world: World) -> None:
        """A shell command without an action reports status and the next step."""
        world.run(Command.SHELL)

        assert world.out.getvalue() == (
            "Explorer menu entry: not installed. "
            "To add it, run: unlatch shell install\n"
        )

    def test_status_out_of_date_and_stale(self, world: World) -> None:
        """Status flags an outdated entry and leftovers from older versions."""
        world.shell.installed = True
        world.shell.current = False
        world.shell.stale = ("old",)

        world.run(Command.SHELL, shell_action=ShellAction.STATUS)

        assert world.out.getvalue() == (
            "Explorer menu entry: installed but out of date. "
            "To update it, run: unlatch shell install\n"
            "1 entries from older versions remain. "
            "To remove them, run: unlatch shell uninstall\n"
        )

    def test_gui_receives_paths(self, world: World) -> None:
        """Gui hands its paths to the window launcher and returns its code."""
        code = world.run(Command.GUI, "a", "b")

        assert (code, world.gui_calls) == (0, [("a", "b")])
