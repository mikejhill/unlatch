"""Start the Qt application, route launches to windows, and run the event loop."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Sequence
from importlib.resources import files
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from unlatch import APP_NAME, VERSION
from unlatch.core.instances import BurstPolicy
from unlatch.engine import Engine
from unlatch.exceptions import AppError
from unlatch.gui.instance import InstanceChannel, InstanceServer
from unlatch.gui.window import MainWindow, WindowServices
from unlatch.targets import TargetResolver

logger = logging.getLogger(__name__)


class WindowManager:
    """Open windows, and put each burst of launches in one window."""

    def __init__(
        self,
        services: Callable[[], WindowServices],
        policy: BurstPolicy | None = None,
    ) -> None:
        self._services = services
        self._policy = policy or BurstPolicy()
        self._windows: list[MainWindow] = []

    @property
    def windows(self) -> tuple[MainWindow, ...]:
        """Windows that are still open."""
        return tuple(window for window in self._windows if window.isVisible())

    def open(self, paths: Sequence[str]) -> MainWindow:
        """Open a new window on ``paths``."""
        window = MainWindow(self._services())
        self._windows = [*self.windows, window]
        window.show()
        if paths:
            window.add_paths(paths)
        return window

    def receive(self, paths: Sequence[str]) -> MainWindow:
        """Add a forwarded launch to the newest window, or open a new one."""
        open_windows = self.windows
        if self._policy.should_join() and open_windows:
            window = open_windows[-1]
            window.add_paths(paths)
        else:
            window = self.open(paths)
        window.raise_()
        window.activateWindow()
        return window


class GuiApplication:
    """The ``unlatch gui`` command."""

    @staticmethod
    def icon() -> QIcon:
        """The application icon."""
        return QIcon(str(files("unlatch") / "assets" / "unlatch.ico"))

    @classmethod
    def launch(cls, paths: Sequence[str]) -> int:
        """Show the window on ``paths`` (or hand them to a running window)."""
        app = QApplication.instance() or QApplication([sys.argv[0]])
        if not isinstance(app, QApplication):
            raise AppError("A non-GUI Qt application is already running")
        app.setApplicationName(APP_NAME)
        app.setApplicationVersion(VERSION)
        app.setWindowIcon(cls.icon())
        try:
            engine = Engine.create()
        except AppError as err:
            QMessageBox.critical(None, APP_NAME, str(err))
            return 1
        absolute = [str(Path(path).absolute()) for path in paths]
        channel = InstanceChannel(elevated=engine.is_elevated())
        if channel.elect(absolute):
            return 0
        manager = WindowManager(lambda: cls.services(engine))
        server = InstanceServer(channel.name)
        server.received.connect(manager.receive)
        server.listen()
        manager.open(absolute)
        try:
            return app.exec()
        finally:
            server.close()
            channel.release()

    @staticmethod
    def services(engine: Engine) -> WindowServices:
        """Window services backed by the engine."""
        from unlatch.native.elevation import Elevation  # noqa: PLC0415

        return WindowServices(
            scan=engine.finder.scan,
            actions=engine.actions,
            resolve=TargetResolver.resolve_one,
            elevated=engine.is_elevated(),
            relaunch_elevated=Elevation.relaunch_elevated,
        )
