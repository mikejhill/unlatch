"""Run CLI commands against the engine."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol, TextIO

from unlatch.cli import MENU_LABEL, Command, Settings, ShellAction
from unlatch.core.actions import ActionSummary
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import AppError
from unlatch.models import ScanReport
from unlatch.output import ReportFormatter

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_HELD = 3


@dataclass(frozen=True, slots=True)
class ShellStatus:
    """The state of the Explorer menu entry."""

    installed: bool
    current: bool
    stale: tuple[str, ...] = ()


class Shell(Protocol):
    """Explorer integration operations."""

    def install(self) -> tuple[str, ...]:
        """Add the current entry; return stale keys removed on the way."""

    def uninstall(self) -> tuple[str, ...]:
        """Remove every entry any version added; return the keys removed."""

    def status(self) -> ShellStatus:
        """Report the entry's state."""


class Resolver(Protocol):
    """Turns raw paths into targets."""

    def resolve(self, paths: Sequence[str]) -> list[TargetSpec]:
        """Resolve and validate paths."""


@dataclass(frozen=True, slots=True)
class Services:
    """Factories for everything a command may need, so tests can swap them."""

    engine: Callable[[], Engine]
    resolver: Resolver
    shell: Callable[[], Shell]
    gui: Callable[[Sequence[str]], int]


class CommandRunner:
    """Execute parsed settings and return a process exit code."""

    def __init__(
        self,
        services: Services,
        out: TextIO,
        prompt: Callable[[str], str] = input,
    ) -> None:
        self._services = services
        self._out = out
        self._prompt = prompt
        # Emphasis only on an interactive terminal, honoring NO_COLOR
        self._color = (
            out.isatty()
            and "NO_COLOR" not in os.environ
            and os.environ.get("TERM") != "dumb"
        )

    def run(self, settings: Settings) -> int:
        """Dispatch to the handler for the command."""
        match settings.command:
            case Command.GUI:
                return self._services.gui(settings.paths)
            case Command.SHELL:
                return self._shell(settings.shell_action or ShellAction.STATUS)
            case Command.SCAN:
                return self._scan(settings)
            case Command.CHECK:
                return self._check(settings)
            case _:  # Command.KILL or Command.RELEASE
                return self._free(settings)

    def _scan(self, settings: Settings) -> int:
        """Print the report."""
        report = self._report(self._services.engine(), settings.paths)
        if settings.as_json:
            self._out.write(ReportFormatter.json(report))
        else:
            self._out.write(ReportFormatter.text(report, color=self._color))
        return EXIT_OK

    def _check(self, settings: Settings) -> int:
        """Print the headline and signal through the exit code."""
        report = self._report(self._services.engine(), settings.paths)
        self._out.write(ReportFormatter.headline(report) + "\n")
        return EXIT_OK if report.is_free else EXIT_HELD

    def _free(self, settings: Settings) -> int:
        """End processes or release handles, then verify the paths are free."""
        engine = self._services.engine()
        report = self._report(engine, settings.paths)
        killing = settings.command is Command.KILL
        candidates = [p for p in report.processes if killing or p.handle_holds]
        if not candidates:
            self._out.write(ReportFormatter.text(report, color=self._color))
            return EXIT_OK if report.is_free else EXIT_ERROR
        self._out.write(ReportFormatter.text(report, color=self._color))
        noun = "process" if len(candidates) == 1 else "processes"
        pronoun = "it" if len(candidates) == 1 else "them"
        question = (
            f"End {len(candidates)} {noun}? Unsaved work in {pronoun} will be lost."
            if killing
            else f"Close the open handles in {len(candidates)} {noun}? "
            "They may misbehave or crash."
        )
        if not settings.assume_yes and not self._confirm(question):
            self._out.write("Nothing was changed.\n")
            return EXIT_ERROR
        if killing:
            summary = engine.actions.end_all(candidates)
        else:
            summary = ActionSummary()
            for process in candidates:
                result = engine.actions.release_all(process)
                summary.succeeded.extend(result.succeeded)
                summary.failed.extend(result.failed)
        verb = "Ended" if killing else "Released"
        self._out.write(ReportFormatter.action_text(verb, summary))
        after = engine.finder.scan(self._services.resolver.resolve(settings.paths))
        self._out.write(ReportFormatter.headline(after) + "\n")
        return EXIT_OK if summary.ok and after.is_free else EXIT_ERROR

    def _shell(self, action: ShellAction) -> int:
        """Install, uninstall, or report the Explorer menu entry."""
        shell = self._services.shell()
        if action is ShellAction.INSTALL:
            stale = shell.install()
            self._out.write(f"Added '{MENU_LABEL}' to the Explorer menu.\n")
            if stale:
                self._out.write(
                    f"Removed {len(stale)} entries left by older versions.\n"
                )
        elif action is ShellAction.UNINSTALL:
            removed = shell.uninstall()
            self._out.write(
                "Removed the Explorer menu entry.\n"
                if removed
                else "The Explorer menu entry was not installed.\n"
            )
        else:
            self._out.write(self._status_text(shell.status()))
        return EXIT_OK

    @staticmethod
    def _status_text(status: ShellStatus) -> str:
        """Describe the entry and what to run next."""
        if not status.installed:
            line = "not installed. To add it, run: unlatch shell install"
        elif status.current:
            line = "installed"
        else:
            line = "installed but out of date. To update it, run: unlatch shell install"
        text = f"Explorer menu entry: {line}\n"
        if status.stale:
            text += (
                f"{len(status.stale)} entries from older versions remain. "
                f"To remove them, run: unlatch shell uninstall\n"
            )
        return text

    def _report(self, engine: Engine, paths: Sequence[str]) -> ScanReport:
        """Resolve the paths and scan them."""
        return engine.finder.scan(self._services.resolver.resolve(paths))

    def _confirm(self, question: str) -> bool:
        """Ask a yes/no question; a closed stdin counts as an error.

        Raises:
            AppError: There is no interactive input to answer the question.
        """
        try:
            answer = self._prompt(f"{question} [y/N] ")
        except EOFError as err:
            raise AppError("Confirmation is required; pass --yes to proceed") from err
        return answer.strip().casefold() in {"y", "yes"}
