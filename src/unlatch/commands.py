"""Run CLI commands against the engine."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol, TextIO

from unlatch.cli import Command, Settings, ShellAction
from unlatch.core.actions import ActionSummary
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import AppError
from unlatch.menu_sync import MenuPreference, PreferenceStore
from unlatch.models import ScanReport
from unlatch.output import ReportFormatter

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_HELD = 3


class Shell(Protocol):
    """Explorer integration operations."""

    def install(self) -> None:
        """Add the menu entry."""

    def uninstall(self) -> None:
        """Remove the menu entry."""

    def is_installed(self) -> bool:
        """True when the entry is present."""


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
    preferences: PreferenceStore | None = None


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
        preferences = self._services.preferences
        if action is ShellAction.INSTALL:
            shell.install()
            if preferences is not None:
                preferences.save(MenuPreference.AUTO)
            self._out.write("Added 'Check locks with Unlatch' to the Explorer menu.\n")
        elif action is ShellAction.UNINSTALL:
            shell.uninstall()
            if preferences is not None:
                preferences.save(MenuPreference.OFF)
            self._out.write(
                "Removed the Explorer menu entry. Unlatch will not add it again "
                "until you run: unlatch shell install\n"
            )
        else:
            state = "installed" if shell.is_installed() else "not installed"
            self._out.write(f"Explorer menu entry: {state}\n")
        return EXIT_OK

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
