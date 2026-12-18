"""Tests for the scan controller, the dialogs, and remaining window paths."""

from __future__ import annotations

import threading
from collections.abc import Sequence

import pytest
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from tests.builders import FILE, report
from unlatch.core.matching import TargetSpec
from unlatch.exceptions import AppError
from unlatch.gui.details import DetailsDialog
from unlatch.gui.prompts import DialogPrompts
from unlatch.gui.scanner import ScanController
from unlatch.gui.window import MainWindow, Page, WindowServices
from unlatch.models import Hold, HoldingProcess, ScanReport

pytestmark = pytest.mark.ux


class Gate:
    """A scan function the test releases step by step."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.release = threading.Semaphore(0)

    def __call__(self, specs: Sequence[TargetSpec]) -> ScanReport:
        """Record the call, wait for release, and return a free report."""
        self.calls.append(tuple(s.target.path for s in specs))
        self.release.acquire(timeout=10)
        return report()


class TestScanController:
    """Tests for ScanController."""

    def test_requests_during_a_scan_coalesce(self, qtbot: QtBot) -> None:
        """Requests made mid-scan collapse into one follow-up with the newest specs."""
        gate = Gate()
        controller = ScanController(gate)
        finished: list[ScanReport] = []
        controller.finished.connect(finished.append)

        controller.request([TargetSpec.of(r"C:\one", is_dir=True)])
        controller.request([TargetSpec.of(r"C:\two", is_dir=True)])
        controller.request([TargetSpec.of(r"C:\three", is_dir=True)])
        gate.release.release()
        qtbot.waitUntil(lambda: len(gate.calls) == 2, timeout=5_000)
        gate.release.release()
        qtbot.waitUntil(lambda: not controller.running, timeout=5_000)

        assert gate.calls == [(r"C:\one",), (r"C:\three",)]
        assert len(finished) == 1, "only the newest scan's result is delivered"

    @pytest.mark.parametrize(
        ("error", "message"),
        [
            (AppError("table too large"), "table too large"),
            (RuntimeError("boom"), "Unexpected error: boom"),
        ],
    )
    def test_failures_are_reported(
        self, qtbot: QtBot, error: Exception, message: str
    ) -> None:
        """Expected and unexpected scan errors both reach the failed signal."""

        def scan(_specs: Sequence[TargetSpec]) -> ScanReport:
            raise error

        controller = ScanController(scan)

        with qtbot.waitSignal(controller.failed, timeout=5_000) as blocker:
            controller.request([TargetSpec.of(FILE, is_dir=False)])

        assert blocker.args == [message]


class TestDialogPrompts:
    """Tests for the real message boxes."""

    @staticmethod
    def press_later(button_text: str) -> None:
        """Click a button in the next modal message box."""

        def click() -> None:
            box = QApplication.activeModalWidget()
            if not isinstance(box, QMessageBox):
                QTimer.singleShot(20, click)
                return
            for button in box.buttons():
                if button.text().replace("&", "") == button_text:
                    button.click()
                    return

        QTimer.singleShot(20, click)

    @pytest.mark.parametrize(("press", "expected"), [("End", True), ("Cancel", False)])
    def test_confirm(self, qtbot: QtBot, press: str, *, expected: bool) -> None:
        """Confirm is True only for the action button."""
        parent = QWidget()
        qtbot.addWidget(parent)
        self.press_later(press)

        assert DialogPrompts().confirm(parent, "T", "Sure?", "End") is expected

    def test_error(self, qtbot: QtBot) -> None:
        """Error shows a box that the user dismisses."""
        parent = QWidget()
        qtbot.addWidget(parent)
        self.press_later("OK")

        DialogPrompts().error(parent, "T", "Failed")

    def test_details_dialog_shows_and_copies_every_fact(self, qtbot: QtBot) -> None:
        """Details lists each fact in a read-only field and Copy copies them all."""
        rows = [
            ("Process", "app.exe (PID 1)"),
            ("Command Line", "app.exe " + "x" * 300),
        ]
        dialog = DetailsDialog("Details", rows, None)
        qtbot.addWidget(dialog)

        dialog.copy()

        fields = {w.accessibleName(): w for w in dialog.findChildren(QLineEdit)}
        boxes = {w.accessibleName(): w for w in dialog.findChildren(QPlainTextEdit)}
        assert fields["Process"].isReadOnly()
        assert boxes["Command Line"].isReadOnly()
        assert boxes["Command Line"].toPlainText() == rows[1][1]
        assert QApplication.clipboard().text() == (
            f"Process: app.exe (PID 1)\nCommand Line: {rows[1][1]}"
        )

    def test_details_closes(self, qtbot: QtBot) -> None:
        """The details dialog closes from its Close button."""
        parent = QWidget()
        qtbot.addWidget(parent)

        def close() -> None:
            dialog = QApplication.activeModalWidget()
            if not isinstance(dialog, DetailsDialog):
                QTimer.singleShot(20, close)
                return
            dialog.reject()

        QTimer.singleShot(20, close)

        DialogPrompts().details(parent, "T", [("Process", "app.exe (PID 1)")])


class NoActions:
    """Actions that must not be used by the test."""

    def end_process(self, process: HoldingProcess) -> None:
        """Fail: not expected."""
        raise AssertionError(process)

    def release(self, process: HoldingProcess, hold: Hold) -> None:
        """Fail: not expected."""
        raise AssertionError((process, hold))


def fail_scan(_specs: Sequence[TargetSpec]) -> ScanReport:
    """A scan that always fails."""
    raise AppError("handle table unreadable")


class TestWindowPaths:
    """Window behavior not covered by the journeys."""

    @pytest.fixture
    def opened(self) -> list[QUrl]:
        """URLs the window asked the shell to open."""
        return []

    @pytest.fixture
    def window(self, qtbot: QtBot, opened: list[QUrl]) -> MainWindow:
        """A window whose scans report the default holder."""
        from tests.builders import holding

        def scan(specs: Sequence[TargetSpec]) -> ScanReport:
            return report([holding()], targets=[s.target for s in specs])

        win = MainWindow(
            WindowServices(
                scan=scan,
                actions=NoActions(),
                resolve=lambda path: TargetSpec.of(path, is_dir=False),
                elevated=True,
                open_url=lambda url: opened.append(url) or True,
            )
        )
        qtbot.addWidget(win)
        win.show()
        return win

    def test_scan_error_shows_error_page(self, qtbot: QtBot) -> None:
        """A failed scan shows the error page with the reason."""
        win = MainWindow(
            WindowServices(
                scan=fail_scan,
                actions=NoActions(),
                resolve=lambda path: TargetSpec.of(path, is_dir=False),
                elevated=True,
            )
        )
        qtbot.addWidget(win)

        win.add_paths([FILE])
        qtbot.waitUntil(lambda: win.current_page() == Page.ERROR, timeout=5_000)

        assert win.status_glyph is None, "the error page alone explains the failure"

    def test_remove_all_targets_returns_to_empty(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """Removing every target shows the empty page and clears the headline."""
        with qtbot.waitSignal(window.report_shown, timeout=5_000):
            window.add_paths([FILE])
        remove = window.findChild(QPushButton, "removeTargets")
        assert remove is not None

        qtbot.mouseClick(remove, Qt.MouseButton.LeftButton)

        assert window.targets == ()
        assert window.current_page() == Page.EMPTY
        headline = window.findChild(QLabel, "headline")
        assert headline is not None
        assert headline.isVisible() is False, "no answer is shown without targets"

    def test_open_location_opens_containing_folder(
        self, qtbot: QtBot, window: MainWindow, opened: list[QUrl]
    ) -> None:
        """Open file location opens the folder that holds the selected file."""
        with qtbot.waitSignal(window.report_shown, timeout=5_000):
            window.add_paths([FILE])
        item = window.tree.topLevelItem(0)
        assert item is not None
        child = item.child(0)
        assert child is not None
        window.tree.setCurrentItem(child)
        actions = {a.text(): a for a in window.context_menu().actions()}

        actions["Open file location"].trigger()

        assert [url.toLocalFile().lstrip("/").replace("/", "\\") for url in opened] == [
            r"C:\work"
        ]
