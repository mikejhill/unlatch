"""Entry points for the ``unlatch`` and ``unlatch-gui`` commands."""

from __future__ import annotations

import io
import logging
import sys
from collections.abc import Callable, Sequence
from importlib.resources import files
from pathlib import Path

from unlatch.cli import Command, CommandLine
from unlatch.commands import EXIT_ERROR, CommandRunner, Services, Shell
from unlatch.engine import Engine
from unlatch.exceptions import AppError
from unlatch.logs import LogSetup
from unlatch.menu_sync import MenuSync, PreferenceStore
from unlatch.targets import TargetResolver

logger = logging.getLogger("unlatch")

EXIT_INTERRUPTED = 130


class Application:
    """Command-line application."""

    def __init__(
        self,
        services: Services | None = None,
        sync_menu: Callable[[], bool] | None = None,
    ) -> None:
        self._services = services or self.default_services()
        self._sync_menu = sync_menu

    @classmethod
    def main(cls) -> None:
        """Run ``unlatch`` with the process arguments and exit."""
        sys.exit(cls.installed().run(sys.argv[1:]))

    @classmethod
    def gui_main(cls) -> None:
        """Run ``unlatch-gui``: open the window on any paths given."""
        sys.exit(cls.installed().run(["gui", *sys.argv[1:]]))

    @classmethod
    def installed(cls) -> Application:
        """The application as installed, keeping the Explorer entry current."""
        if sys.platform != "win32":
            return cls()
        from unlatch.native.shell import ShellIntegration  # noqa: PLC0415

        sync = MenuSync(ShellIntegration(icon=cls.icon_path()), PreferenceStore())
        return cls(sync_menu=sync.sync)

    def run(self, argv: Sequence[str]) -> int:
        """Parse, execute, and return the exit code."""
        settings = CommandLine().parse(argv)
        LogSetup.configure(settings.log_level)
        # pythonw (the GUI and the Explorer menu) has no stdout
        out = sys.stdout if sys.stdout is not None else io.StringIO()
        if self._sync_menu is not None and settings.command is not Command.SHELL:
            self._sync_menu()
        runner = CommandRunner(self._services, out)
        try:
            return runner.run(settings)
        except AppError as err:
            logger.error("%s", err)  # noqa: TRY400 - expected errors need no trace
            return EXIT_ERROR
        except KeyboardInterrupt:
            return EXIT_INTERRUPTED
        except Exception:
            # Windowed runs have no console: the log file is the only record
            logger.exception("Unexpected error")
            return EXIT_ERROR

    @staticmethod
    def icon_path() -> Path:
        """Location of the packaged Windows icon."""
        return Path(str(files("unlatch") / "assets" / "unlatch.ico"))

    @classmethod
    def default_services(cls) -> Services:
        """Services backed by the real Windows implementations."""

        def shell() -> Shell:
            """Create the registry integration (Windows only)."""
            from unlatch.native.shell import ShellIntegration  # noqa: PLC0415

            return ShellIntegration(icon=cls.icon_path())

        def gui(paths: Sequence[str]) -> int:
            """Open the window."""
            from unlatch.gui.app import GuiApplication  # noqa: PLC0415

            return GuiApplication.launch(paths)

        return Services(
            engine=Engine.create,
            resolver=TargetResolver(),
            shell=shell,
            gui=gui,
            preferences=PreferenceStore(),
        )


if __name__ == "__main__":
    Application.main()
