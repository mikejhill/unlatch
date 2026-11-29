"""Tests for how the GUI application starts."""

from __future__ import annotations

import sys
import threading

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, holding
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.gui.app import DeferredEngine, GuiApplication
from unlatch.gui.instance import InstanceChannel
from unlatch.gui.window import MainWindow, Page
from unlatch.models import Hold, HoldKind

pytestmark = pytest.mark.ux


class CountingFactory:
    """Builds a fake engine and counts how often it was asked to."""

    def __init__(self) -> None:
        self.calls = 0
        processes = FakeProcesses.of([holding().identity])
        self.handles = FakeHandles({(100, 0x40): FILE})
        source = LiveSource(processes, self.handles)
        self.engine = Engine(
            LockFinder([source], processes, elevated=lambda: False),
            LockActions(processes, self.handles),
            lambda: False,
        )

    def __call__(self) -> Engine:
        """Return the engine."""
        self.calls += 1
        return self.engine


class TestDeferredEngine:
    """The engine is built on first use, once."""

    def test_nothing_is_built_until_first_use(self) -> None:
        """Creating the wrapper costs nothing."""
        factory = CountingFactory()

        DeferredEngine(factory)

        assert factory.calls == 0

    def test_scan_builds_once_and_delegates(self) -> None:
        """Every scan uses the same engine."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)
        spec = TargetSpec.of(FILE, is_dir=False)

        reports = [deferred.scan([spec]) for _ in range(3)]

        assert factory.calls == 1
        assert [len(r.processes) for r in reports] == [1, 1, 1]

    def test_concurrent_first_use_builds_once(self) -> None:
        """Scans racing on worker threads still share one engine."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)
        threads = [threading.Thread(target=deferred.get) for _ in range(8)]

        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert factory.calls == 1

    def test_actions_reach_the_engine(self) -> None:
        """Closing a handle goes through the engine's verified actions."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)

        deferred.release(holding(), Hold(FILE, HoldKind.HANDLE, 0x40))

        assert factory.handles.closed == [(100, 0x40)]


class TestLaunch:
    """GuiApplication.launch up to the event loop."""

    def test_icon_is_packaged(self, qapp: QApplication) -> None:
        """The window icon loads from the package's assets."""
        del qapp

        assert not GuiApplication.icon().isNull()

    def test_not_windows_explains_and_fails(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Off Windows, launch says why and exits with 1."""
        del qapp
        shown: list[str] = []
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(
            QMessageBox, "critical", lambda _parent, _title, text: shown.append(text)
        )

        assert GuiApplication.launch([FILE]) == 1
        assert shown == ["Unlatch inspects Windows processes and runs on Windows"]

    @pytest.mark.skipif(sys.platform != "win32", reason="reads the real token")
    def test_forwarded_launch_opens_no_window(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A launch a running window accepts exits at once."""
        del qapp
        monkeypatch.setattr(InstanceChannel, "elect", lambda _self, _paths: True)

        assert GuiApplication.launch([FILE]) == 0

    @pytest.mark.skipif(sys.platform != "win32", reason="reads the real token")
    def test_primary_launch_opens_a_window_before_any_scan(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The first launch shows a window and runs the event loop."""
        monkeypatch.setenv("LOGNAME", "unlatch-launch-test")
        shown: list[int] = []

        def run_loop() -> int:
            """Record the windows on screen when the loop would start."""
            for widget in qapp.topLevelWidgets():
                if isinstance(widget, MainWindow) and widget.isVisible():
                    shown.append(widget.current_page())
                    widget.close()
            return 0

        monkeypatch.setattr(QApplication, "exec", staticmethod(run_loop))

        assert GuiApplication.launch([]) == 0
        assert shown == [Page.EMPTY], "one window, showing the empty page"
