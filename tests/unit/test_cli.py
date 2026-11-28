"""Tests for command-line parsing."""

from __future__ import annotations

import pytest

from unlatch import VERSION
from unlatch.cli import Command, CommandLine, Settings, ShellAction


class TestCommandLine:
    """Tests for CommandLine.parse."""

    def test_no_arguments_opens_gui(self) -> None:
        """Running with no arguments opens the window with no targets."""
        assert CommandLine().parse([]) == Settings(Command.GUI)

    def test_scan_with_json(self) -> None:
        """Scan takes paths and --json."""
        result = CommandLine().parse(["scan", "a.txt", "b", "--json"])

        assert result == Settings(Command.SCAN, ("a.txt", "b"), as_json=True)

    @pytest.mark.parametrize("command", ["scan", "check", "kill", "release"])
    def test_path_commands_require_a_path(
        self, command: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Commands that act on paths exit with usage error 2 without one."""
        with pytest.raises(SystemExit) as excinfo:
            CommandLine().parse([command])

        assert excinfo.value.code == 2
        assert "PATH" in capsys.readouterr().err

    @pytest.mark.parametrize("flag", ["-y", "--yes"])
    def test_kill_yes(self, flag: str) -> None:
        """Kill accepts -y and --yes."""
        result = CommandLine().parse(["kill", "x", flag])

        assert (result.command, result.assume_yes) == (Command.KILL, True)

    def test_release_defaults_to_asking(self) -> None:
        """Release asks for confirmation unless told otherwise."""
        result = CommandLine().parse(["release", "x"])

        assert (result.command, result.assume_yes) == (Command.RELEASE, False)

    def test_gui_paths_are_optional(self) -> None:
        """Gui accepts zero or more paths."""
        assert CommandLine().parse(["gui", "a", "b"]).paths == ("a", "b")
        assert CommandLine().parse(["gui"]).paths == ()

    @pytest.mark.parametrize("action", list(ShellAction))
    def test_shell_actions(self, action: ShellAction) -> None:
        """Shell takes one of its actions."""
        result = CommandLine().parse(["shell", action.value])

        assert (result.command, result.shell_action) == (Command.SHELL, action)

    def test_shell_rejects_unknown_action(self) -> None:
        """An unknown shell action is a usage error."""
        with pytest.raises(SystemExit) as excinfo:
            CommandLine().parse(["shell", "explode"])

        assert excinfo.value.code == 2

    def test_log_level_is_case_insensitive(self) -> None:
        """--log-level accepts lowercase names and stores them uppercase."""
        assert CommandLine().parse(["--log-level", "debug", "gui"]).log_level == "DEBUG"

    def test_default_log_level(self) -> None:
        """Diagnostics default to warnings only."""
        assert CommandLine().parse(["gui"]).log_level == "WARNING"

    def test_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        """--version prints the program name and version, then exits 0."""
        with pytest.raises(SystemExit) as excinfo:
            CommandLine().parse(["--version"])

        assert excinfo.value.code == 0
        assert capsys.readouterr().out.strip() == f"unlatch {VERSION}"

    def test_parser_exposes_help(self) -> None:
        """The parser's help names every subcommand."""
        text = CommandLine().parser.format_help()

        for command in Command:
            assert command.value in text, command
