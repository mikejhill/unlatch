"""Command-line parsing into typed settings."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from unlatch import APP_NAME, VERSION

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
MENU_LABEL = "Check locks with Unlatch"
EXPLORER_HELP = (
    f"Explorer menu: Unlatch never changes the File Explorer menu on its own. "
    f"Run 'unlatch shell install' once to add '{MENU_LABEL}' for your account "
    "(no administrator rights needed), and run it again after an upgrade if "
    "'unlatch shell status' says the entry is out of date. 'unlatch shell "
    "uninstall' removes the entry, including any left by older versions; run it "
    "before uninstalling Unlatch."
)


class Command(StrEnum):
    """Top-level subcommands."""

    SCAN = "scan"
    CHECK = "check"
    KILL = "kill"
    RELEASE = "release"
    GUI = "gui"
    SHELL = "shell"


class ShellAction(StrEnum):
    """Explorer integration actions."""

    INSTALL = "install"
    UNINSTALL = "uninstall"
    STATUS = "status"


@dataclass(frozen=True, slots=True)
class Settings:
    """Everything one invocation asked for."""

    command: Command
    paths: tuple[str, ...] = ()
    as_json: bool = False
    assume_yes: bool = False
    shell_action: ShellAction | None = None
    log_level: str = "WARNING"


class CommandLine:
    """Parser for the ``unlatch`` command."""

    def __init__(self) -> None:
        self._parser = self._build_parser()

    @property
    def parser(self) -> argparse.ArgumentParser:
        """The underlying parser (for help text)."""
        return self._parser

    def parse(self, argv: Sequence[str]) -> Settings:
        """Parse arguments; no arguments at all opens the GUI."""
        args = self._parser.parse_args(list(argv) or ["gui"])
        command = Command(args.command)
        shell_action = getattr(args, "action", None)
        return Settings(
            command=command,
            paths=tuple(getattr(args, "paths", ()) or ()),
            as_json=bool(getattr(args, "json", False)),
            assume_yes=bool(getattr(args, "yes", False)),
            shell_action=ShellAction(shell_action) if shell_action else None,
            log_level=str(args.log_level),
        )

    @staticmethod
    def _build_parser() -> argparse.ArgumentParser:
        """Define the subcommands and their arguments."""
        parser = argparse.ArgumentParser(
            prog="unlatch",
            description=f"{APP_NAME}: find and free whatever is holding a file "
            "or folder on Windows.",
            epilog=EXPLORER_HELP,
        )
        parser.add_argument(
            "--version", action="version", version=f"%(prog)s {VERSION}"
        )
        parser.add_argument(
            "--log-level",
            choices=LOG_LEVELS,
            default="WARNING",
            type=str.upper,
            help="diagnostic detail on stderr (default: %(default)s)",
        )
        commands = parser.add_subparsers(
            dest="command", required=True, metavar="COMMAND"
        )

        scan = commands.add_parser(Command.SCAN, help="list what holds the paths")
        CommandLine._add_paths(scan)
        scan.add_argument("--json", action="store_true", help="print JSON")

        check = commands.add_parser(
            Command.CHECK,
            help="exit 0 if the paths are free, 3 if something holds them",
        )
        CommandLine._add_paths(check)

        kill = commands.add_parser(
            Command.KILL, help="end every process holding the paths"
        )
        CommandLine._add_paths(kill)
        CommandLine._add_yes(kill)

        release = commands.add_parser(
            Command.RELEASE,
            help="close the open handles on the paths without ending processes "
            "(advanced: the program may misbehave)",
        )
        CommandLine._add_paths(release)
        CommandLine._add_yes(release)

        gui = commands.add_parser(Command.GUI, help="open the window (the default)")
        gui.add_argument("paths", nargs="*", metavar="PATH", help="file or folder")

        shell = commands.add_parser(
            Command.SHELL,
            help=f"add, remove, or check the '{MENU_LABEL}' Explorer menu entry",
            description=EXPLORER_HELP,
        )
        shell.add_argument(
            "action",
            choices=[action.value for action in ShellAction],
            help="install: add or update the entry; uninstall: remove it and any "
            "entries from older versions; status: report it",
        )
        return parser

    @staticmethod
    def _add_paths(parser: argparse.ArgumentParser) -> None:
        """Add the required path arguments."""
        parser.add_argument("paths", nargs="+", metavar="PATH", help="file or folder")

    @staticmethod
    def _add_yes(parser: argparse.ArgumentParser) -> None:
        """Add the confirmation bypass flag."""
        parser.add_argument(
            "-y", "--yes", action="store_true", help="do not ask for confirmation"
        )
