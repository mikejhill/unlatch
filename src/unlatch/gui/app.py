"""Start the Qt application, route launches to windows, and run the event loop."""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from unlatch import APP_NAME, VERSION
from unlatch.core.instances import BurstPolicy
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import AppError
from unlatch.gui.instance import InstanceChannel, InstanceServer
from unlatch.gui.window import MainWindow, WindowServices
from unlatch.models import Hold, HoldingProcess, ScanReport
from unlatch.targets import TargetResolver

logger = logging.getLogger(__name__)

APP_USER_MODEL_ID = "MikeHill.Unlatch"
ASSETS = Path(__file__).resolve().parent.parent / "assets"


class DeferredEngine:
    """The engine, built on first use so the window can show first.

    Loading psutil and the native handle layer takes about a tenth of a
    second. The first scan runs on a worker thread, so it pays that cost
    there instead of keeping the window from appearing.
    """

    def __init__(self, factory: Callable[[], Engine] = Engine.create) -> None:
        self._factory = factory
        self._engine: Engine | None = None
        self._lock = threading.Lock()

    def get(self) -> Engine:
        """The engine, built now if this is the first use."""
        with self._lock:
            if self._engine is None:
                self._engine = self._factory()
            return self._engine

    def scan(self, specs: Sequence[TargetSpec]) -> ScanReport:
        """Scan with the engine's finder."""
        return self.get().finder.scan(specs)

    def end_process(self, process: HoldingProcess) -> None:
        """End a process with the engine's verified actions."""
        self.get().actions.end_process(process)

    def release(self, process: HoldingProcess, hold: Hold) -> None:
        """Close a handle with the engine's verified actions."""
        self.get().actions.release(process, hold)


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
        return QIcon(str(ASSETS / "unlatch.ico"))

    @staticmethod
    def set_taskbar_identity() -> None:
        """Group Unlatch's windows as Unlatch, not with other pythonw.exe apps.

        Windows groups taskbar buttons by AppUserModelID, which defaults to
        the executable; every pythonw.exe app would otherwise share one group.
        """
        if sys.platform != "win32":
            return
        import ctypes  # noqa: PLC0415 - Windows only

        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            ctypes.c_wchar_p(APP_USER_MODEL_ID)
        )
        if result != 0:
            logger.warning(
                "Could not set the taskbar identity (%#x)", result & 0xFFFFFFFF
            )

    @staticmethod
    def taskbar_identity() -> str | None:
        """The process's explicit AppUserModelID, if one is set."""
        if sys.platform != "win32":
            return None
        import ctypes  # noqa: PLC0415 - Windows only

        value = ctypes.c_wchar_p()
        if ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(
            ctypes.byref(value)
        ):
            return None
        try:
            return value.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(value)

    @classmethod
    def launch(cls, paths: Sequence[str]) -> int:
        """Show the window on ``paths`` (or hand them to a running window)."""
        cls.set_taskbar_identity()
        app = QApplication.instance() or QApplication([sys.argv[0]])
        if not isinstance(app, QApplication):
            raise AppError("A non-GUI Qt application is already running")
        app.setApplicationName(APP_NAME)
        app.setApplicationVersion(VERSION)
        app.setWindowIcon(cls.icon())
        try:
            Engine.require_windows()
        except AppError as err:
            QMessageBox.critical(None, APP_NAME, str(err))
            return 1
        from unlatch.native.elevation import Elevation  # noqa: PLC0415 - win32 only

        elevated = Elevation.is_elevated()
        absolute = [str(Path(path).absolute()) for path in paths]
        channel = InstanceChannel(elevated=elevated)
        if channel.elect(absolute):
            return 0
        engine = DeferredEngine()
        manager = WindowManager(lambda: cls.services(engine, elevated=elevated))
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
    def services(engine: DeferredEngine, *, elevated: bool) -> WindowServices:
        """Window services backed by the engine."""
        from unlatch.native.elevation import Elevation  # noqa: PLC0415

        return WindowServices(
            scan=engine.scan,
            actions=engine,
            resolve=TargetResolver.resolve_one,
            elevated=elevated,
            relaunch_elevated=Elevation.relaunch_elevated,
        )
