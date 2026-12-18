"""UX journeys: each test proves one row of docs/design/ux-contract.md.

The window runs with the real scan engine core over a fake machine, so these
journeys run on any OS (offscreen on Linux CI) and assert only on what the
user can see or do.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, identity
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder, SourceResult
from unlatch.core.matching import TargetMatcher, TargetSpec, WindowsPath
from unlatch.exceptions import PlatformError, TargetError
from unlatch.gui.app import APP_USER_MODEL_ID, GuiApplication
from unlatch.gui.icons import Glyph
from unlatch.gui.results import ResultsTree
from unlatch.gui.targets import ChipStrip
from unlatch.gui.theme import DARK, LIGHT
from unlatch.gui.window import MainWindow, Page, WindowServices
from unlatch.models import ProcessDetails, ScanReport

pytestmark = pytest.mark.ux

SCAN_MS = 10_000
Snapshot = Callable[[QWidget, str], None]


@dataclass
class RecordingPrompts:
    """Prompts that answer from a script and record what was asked."""

    answer: bool = True
    questions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    shown: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)

    def confirm(self, parent: QWidget, title: str, text: str, action: str) -> bool:
        """Record the question and return the scripted answer."""
        del parent
        self.questions.append(f"{title}|{text}|{action}")
        return self.answer

    def error(self, parent: QWidget, title: str, text: str) -> None:
        """Record the error."""
        del parent, title
        self.errors.append(text)

    def details(
        self, parent: QWidget, title: str, rows: Sequence[tuple[str, str]]
    ) -> None:
        """Record the details shown."""
        del parent
        self.shown.append((title, list(rows)))


@dataclass
class Machine:
    """A fake Windows machine the window scans and acts on."""

    processes: FakeProcesses
    handles: FakeHandles
    modules: dict[int, str]
    prompts: RecordingPrompts = field(default_factory=RecordingPrompts)
    elevated: bool = False
    hidden: set[int] = field(default_factory=set)
    gate: threading.Event | None = None
    relaunched: list[tuple[str, ...]] = field(default_factory=list)
    refuse_relaunch: bool = False
    picks: list[str] = field(default_factory=list)
    pick_calls: int = 0

    def scan(self, specs: Sequence[TargetSpec]) -> ScanReport:
        """Scan with the real finder, optionally waiting on the gate first."""
        if self.gate is not None:
            self.gate.wait(10)
        source = LiveSource(self.processes, self.handles, self.modules)
        source_with_hidden = HiddenSource(source, self.hidden)
        finder = LockFinder(
            [source_with_hidden], self.processes, elevated=lambda: self.elevated
        )
        return finder.scan(specs)

    @staticmethod
    def resolve(path: str) -> TargetSpec:
        """Accept Windows paths; 'missing' paths do not exist."""
        if "missing" in path:
            raise TargetError(f"No such file or folder: {path}")
        # Qt spells a Windows file URL as /C:/... on other platforms
        bare = path.lstrip("/")
        text = bare if WindowsPath.is_absolute(bare) else "C:\\" + bare
        leaf = text.rstrip("\\").rsplit("\\", 1)[-1]
        return TargetSpec.of(text, is_dir="." not in leaf)

    def relaunch(self, paths: Sequence[str]) -> None:
        """Record or refuse an elevated relaunch."""
        if self.refuse_relaunch:
            raise PlatformError("Unlatch was not restarted as administrator")
        self.relaunched.append(tuple(paths))

    def services(self) -> WindowServices:
        """Window services bound to this machine."""
        return WindowServices(
            scan=self.scan,
            actions=LockActions(self.processes, self.handles),
            resolve=self.resolve,
            elevated=self.elevated,
            relaunch_elevated=self.relaunch,
            prompts=self.prompts,
            pick=self.pick,
        )

    def pick(self, parent: QWidget) -> list[str]:
        """Answer a picker request from ``picks``."""
        del parent
        self.pick_calls += 1
        return list(self.picks)


@dataclass
class HiddenSource:
    """Wraps a source and reports some PIDs as inaccessible."""

    inner: LiveSource
    hidden: set[int]
    name: str = "hidden"

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Collect from the inner source and add the hidden PIDs."""
        result = self.inner.collect(matcher, exclude)
        result.inaccessible.update(self.hidden)
        return result


@pytest.fixture
def machine() -> Machine:
    """Word holds the document by handle; a host process loads it as a module."""
    processes = FakeProcesses.of(
        [identity(100, "WINWORD.EXE"), identity(200, "explorer.exe", user=r"PC\me")]
    )
    handles = FakeHandles({(100, 0x40): FILE})
    return Machine(processes, handles, {200: FILE})


@pytest.fixture
def window(qtbot: QtBot, machine: Machine) -> MainWindow:
    """A shown window over the fake machine."""
    win = MainWindow(machine.services())
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    # Shortcuts only reach the active window
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow, timeout=5_000)
    return win


def open_on(qtbot: QtBot, window: MainWindow, *paths: str) -> None:
    """Add targets and wait for the scan to show."""
    with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
        window.add_paths(list(paths))


def page_title(window: MainWindow) -> str:
    """Text of the visible page's title label."""
    labels = [
        label for label in window.findChildren(QLabel, "pageTitle") if label.isVisible()
    ]
    return labels[0].text() if labels else ""


def select_process(window: MainWindow, pid: int) -> None:
    """Select the process row with ``pid``."""
    for index in range(window.tree.topLevelItemCount()):
        item = window.tree.topLevelItem(index)
        if item is not None and item.text(1) == str(pid):
            window.tree.setCurrentItem(item)
            return
    raise AssertionError(f"PID {pid} is not listed")


def select_first_hold(window: MainWindow, pid: int) -> None:
    """Select the first hold row of the process with ``pid``."""
    for index in range(window.tree.topLevelItemCount()):
        item = window.tree.topLevelItem(index)
        if item is not None and item.text(1) == str(pid):
            child = item.child(0)
            assert child is not None, f"PID {pid} has no hold rows"
            window.tree.setCurrentItem(child)
            return
    raise AssertionError(f"PID {pid} is not listed")


class TestJourneys:
    """User-visible promises of the main window."""

    def test_empty_window_invites_targets(
        self, window: MainWindow, snapshot: Snapshot
    ) -> None:
        """UX-01: with no targets, the window invites a drop."""
        snapshot(window, "empty")

        assert window.current_page() == Page.EMPTY
        assert page_title(window) == "Drop files or folders here"
        assert window.windowTitle() == "Unlatch"

    def test_scan_runs_in_background(
        self, qtbot: QtBot, window: MainWindow, machine: Machine, snapshot: Snapshot
    ) -> None:
        """UX-02: a progress page shows while scanning and the UI stays live."""
        machine.gate = threading.Event()

        window.add_paths([FILE])
        qtbot.waitUntil(lambda: window.current_page() == Page.SCANNING, timeout=2_000)
        snapshot(window, "scanning")
        window.resize(700, 500)
        qtbot.wait(50)
        alive = window.current_page() == Page.SCANNING and window.width() == 700
        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            machine.gate.set()

        assert alive, "the window stopped responding during the scan"
        assert window.current_page() == Page.RESULTS

    def test_free_target_says_so(
        self, qtbot: QtBot, window: MainWindow, snapshot: Snapshot
    ) -> None:
        """UX-03: a free target is reported plainly with what the user can do."""
        open_on(qtbot, window, r"C:\free\notes.docx")
        snapshot(window, "free")

        assert window.current_page() == Page.FREE
        assert page_title(window) == "Free to rename, move, or delete"
        assert window.headline == "Nothing is holding notes.docx."
        assert window.summary_detail.startswith("checked in")

    def test_results_list_programs_and_holds(
        self, qtbot: QtBot, window: MainWindow, snapshot: Snapshot
    ) -> None:
        """UX-04: programs are listed with PID, user, and labelled holds."""
        open_on(qtbot, window, FILE)
        snapshot(window, "results")
        rows = []
        for index in range(window.tree.topLevelItemCount()):
            item = window.tree.topLevelItem(index)
            assert item is not None
            children = [item.child(c) for c in range(item.childCount())]
            kinds = [child.text(0) for child in children if child is not None]
            rows.append((item.text(0), item.text(1), item.text(2), kinds))

        assert window.headline == "report.docx is held by 2 processes."
        assert rows == [
            ("explorer.exe", "200", r"PC\me", ["Loaded module"]),
            ("WINWORD.EXE", "100", r"PC\me", ["Handle 0x40"]),
        ]

    def test_end_process_asks_and_cancel_keeps_running(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-05: End asks with the program's name and PID; cancel changes nothing."""
        open_on(qtbot, window, FILE)
        select_process(window, 100)
        machine.prompts.answer = False

        qtbot.keyClick(window, Qt.Key.Key_Delete)

        assert machine.prompts.questions == [
            "End process|End WINWORD.EXE (PID 100, PC\\me)?\n\n"
            "Any unsaved work in it will be lost.|End process"
        ]
        assert machine.processes.terminated == []

    def test_end_process_then_rescans(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-06: after ending a program the list refreshes without it."""
        open_on(qtbot, window, FILE)
        select_process(window, 100)

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.keyClick(window, Qt.Key.Key_Delete)

        assert machine.processes.terminated == [100]
        assert window.headline == "report.docx is held by 1 process."

    def test_refused_action_explains_and_refreshes(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-07: a stale row is refused with a reason, then the list refreshes."""
        open_on(qtbot, window, FILE)
        select_process(window, 100)
        machine.processes.running[100] = identity(100, "notepad.exe")

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.keyClick(window, Qt.Key.Key_Delete)

        assert machine.processes.terminated == []
        assert len(machine.prompts.errors) == 1
        assert "now belongs to a different process" in machine.prompts.errors[0]

    def test_visibility_banner_and_hidden_count(
        self, qtbot: QtBot, machine: Machine
    ) -> None:
        """UX-08: a standard window explains hidden programs; elevated does not."""
        machine.hidden = {7, 8, 9}
        standard = MainWindow(machine.services())
        qtbot.addWidget(standard)
        standard.show()
        open_on(qtbot, standard, FILE)
        machine.elevated = True
        elevated = MainWindow(machine.services())
        qtbot.addWidget(elevated)
        elevated.show()

        banner = standard.findChild(QWidget, "elevationBanner")
        elevated_banner = elevated.findChild(QWidget, "elevationBanner")
        assert banner is not None
        assert elevated_banner is not None
        assert banner.isVisible() is True
        assert elevated_banner.isVisible() is False
        assert standard.hidden_note == (
            "3 processes started by other users or as administrator are hidden "
            "and could also hold these items."
        )
        assert "hidden" not in standard.summary_detail

    def test_restart_elevated_keeps_targets(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-09: Restart as administrator relaunches on the targets and closes."""
        open_on(qtbot, window, FILE)
        button = next(
            b
            for b in window.findChildren(QPushButton)
            if b.text() == "Restart as administrator"
        )

        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

        assert machine.relaunched == [(FILE,)]
        assert window.isVisible() is False

    def test_declined_elevation_keeps_window(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-09: declining the UAC prompt keeps the window and says why."""
        machine.refuse_relaunch = True
        open_on(qtbot, window, FILE)
        button = next(
            b
            for b in window.findChildren(QPushButton)
            if b.text() == "Restart as administrator"
        )

        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

        assert window.isVisible() is True
        assert "not restarted as administrator" in window.statusBar().currentMessage()

    def test_keyboard_shortcuts(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-10: F5 rescans, Ctrl+F filters, Escape clears then closes."""
        open_on(qtbot, window, FILE)
        del machine.processes.running[200]

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.keyClick(window, Qt.Key.Key_F5)
        qtbot.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        focused = QApplication.focusWidget()
        qtbot.keyClicks(focused, "zzz")
        filtered_hidden = all(
            item.isHidden()
            for item in (
                window.tree.topLevelItem(i)
                for i in range(window.tree.topLevelItemCount())
            )
            if item is not None
        )
        qtbot.keyClick(focused, Qt.Key.Key_Escape)
        text_after_escape = getattr(focused, "text", lambda: None)()
        qtbot.keyClick(window, Qt.Key.Key_Escape)

        assert window.headline == "report.docx is held by 1 process."
        assert focused is not None
        assert focused.objectName() != "results"
        assert filtered_hidden is True
        assert text_after_escape == ""
        assert window.isVisible() is False

    def test_filter_hides_non_matching(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-11: the filter matches name, PID, user, and held paths."""
        open_on(qtbot, window, FILE)
        filter_box = next(
            w
            for w in window.findChildren(QLineEdit)
            if w.placeholderText().startswith("Filter")
        )

        visible: dict[str, list[str]] = {}
        for text in ("word", "200", "report.docx", "nothing"):
            filter_box.setText(text)
            visible[text] = [
                item.text(0)
                for item in (
                    window.tree.topLevelItem(i)
                    for i in range(window.tree.topLevelItemCount())
                )
                if item is not None and not item.isHidden()
            ]

        assert visible == {
            "word": ["WINWORD.EXE"],
            "200": ["explorer.exe"],
            "report.docx": ["explorer.exe", "WINWORD.EXE"],
            "nothing": [],
        }

    def test_drop_adds_targets_and_reports_bad_paths(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-12: drops add targets once; a missing path goes to the status bar."""
        mime = QMimeData()
        mime.setUrls(
            [
                QUrl.fromLocalFile("C:/work/report.docx"),
                QUrl.fromLocalFile("C:/work/report.docx"),
                QUrl.fromLocalFile("C:/work/missing.docx"),
            ]
        )
        drop = QDropEvent(
            QPoint(10, 10).toPointF(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            window.dropEvent(drop)

        assert window.targets == (FILE,)
        assert "missing.docx" in (window.statusBar().currentMessage())

    def test_release_is_advanced_and_warns(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-13: release is a context-menu action that warns; modules cannot."""
        open_on(qtbot, window, FILE)
        select_process(window, 200)
        module_menu = {a.text(): a.isEnabled() for a in window.context_menu().actions()}
        select_process(window, 100)
        menu = {a.text(): a for a in window.context_menu().actions()}

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            menu["Close its handles (advanced)…"].trigger()

        assert module_menu["Close handles: it holds no open handles"] is False
        assert (
            "may lose unsaved work, damage the file, or crash"
            in (machine.prompts.questions[0])
        )
        assert machine.handles.closed == [(100, 0x40)]
        assert machine.processes.terminated == []

    def test_selection_survives_refresh(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-14: the selected program stays selected after F5."""
        open_on(qtbot, window, FILE)
        select_process(window, 100)

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            window.refresh()

        selected = window.selected_process()
        assert selected is not None
        assert selected.pid == 100

    def test_copy_details(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-15: Ctrl+C copies the selected rows, or the whole report."""
        open_on(qtbot, window, FILE)
        clipboard = QGuiApplication.clipboard()

        qtbot.keyClick(window.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        whole = clipboard.text()
        select_process(window, 100)
        qtbot.keyClick(window.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        single = clipboard.text()

        assert whole.startswith(f"{FILE} is held by 2 processes.")
        assert single == "WINWORD.EXE\t100\tPC\\me\t1 hold\n"

    def test_title_names_targets(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-16: the title names the first target and counts the rest."""
        open_on(qtbot, window, FILE)
        single = window.windowTitle()
        open_on(qtbot, window, r"C:\other", r"C:\third")

        assert single == "report.docx - Unlatch"
        assert window.windowTitle() == "report.docx and 2 more - Unlatch"


class TestVisualJourneys:
    """Promises about the look of the window."""

    def test_answer_icon_matches_the_outcome(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-17: a held target shows a closed lock; a free one an open lock."""
        before = window.status_glyph
        open_on(qtbot, window, FILE)
        held = window.status_glyph
        open_on(qtbot, window, r"C:\free\notes.docx")
        window.tree.clearSelection()

        assert before is None, "no answer is shown before anything is checked"
        assert held is Glyph.LOCKED

    def test_free_target_shows_open_lock(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-17: a free target shows the open lock."""
        open_on(qtbot, window, r"C:\free\notes.docx")

        assert window.status_glyph is Glyph.UNLOCKED

    def test_empty_window_offers_add_buttons(self, window: MainWindow) -> None:
        """UX-18: the empty state offers one Add button, and nothing else."""
        buttons = [
            button.text()
            for button in window.findChildren(QPushButton)
            if button.isVisible()
        ]

        assert buttons == ["Add files or folders…"]

    def test_follows_windows_color_scheme(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-19: the window restyles itself when Windows switches light or dark."""
        hints = QGuiApplication.styleHints()
        original = hints.colorScheme()
        try:
            hints.setColorScheme(Qt.ColorScheme.Dark)
            if hints.colorScheme() != Qt.ColorScheme.Dark:
                pytest.skip("this Qt platform cannot override the color scheme")
            qtbot.waitUntil(lambda: DARK.window in window.styleSheet(), timeout=2_000)
            hints.setColorScheme(Qt.ColorScheme.Light)
            qtbot.waitUntil(lambda: LIGHT.window in window.styleSheet(), timeout=2_000)
        finally:
            hints.setColorScheme(original)

    def test_failed_check_offers_retry(self, qtbot: QtBot, machine: Machine) -> None:
        """UX-20: a failed check explains itself and Try again checks again."""
        calls: list[int] = []

        def scan(specs: Sequence[TargetSpec]) -> ScanReport:
            calls.append(len(specs))
            if len(calls) == 1:
                raise PlatformError("the handle table could not be read")
            return machine.scan(specs)

        services = machine.services()
        window = MainWindow(
            WindowServices(
                scan=scan,
                actions=services.actions,
                resolve=services.resolve,
                elevated=services.elevated,
            )
        )
        qtbot.addWidget(window)
        window.show()
        window.add_paths([FILE])
        qtbot.waitUntil(lambda: window.current_page() == Page.ERROR, timeout=5_000)
        retry = next(
            b for b in window.findChildren(QPushButton) if b.text() == "Try again"
        )

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.mouseClick(retry, Qt.MouseButton.LeftButton)

        assert window.headline == "report.docx is held by 2 processes."


FREE = r"C:\free\notes.docx"


class TestAddButton:
    """The Add control opens the one picker."""

    def test_add_opens_the_picker_for_files_and_folders(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-21: Add opens one picker, whose choices are added."""
        open_on(qtbot, window, FREE)
        machine.picks = [FILE]
        button = window.findChild(QPushButton, "addTargets")
        assert button is not None

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

        assert button.text() == "Add…"
        assert window.targets == (FREE, FILE)
        assert machine.pick_calls == 1

    def test_ctrl_o_opens_the_picker(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-21: Ctrl+O opens the same picker."""
        qtbot.keyClick(window, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)

        assert machine.pick_calls == 1


class TestRoundTwo:
    """Promises added after the 0.4.0 review."""

    def test_selection_is_one_band(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-22: a selected row is one continuous band, not a bubble per cell."""
        open_on(qtbot, window, FILE)
        sheet = window.styleSheet()
        rule = sheet[sheet.index("QTreeWidget::item {") :].split("}", 1)[0]

        assert (
            window.tree.selectionBehavior()
            == QAbstractItemView.SelectionBehavior.SelectRows
        )
        assert "border-radius" not in rule
        assert "show-decoration-selected: 1" in sheet
        assert "::branch" not in sheet, "styling branches hides the chevrons"

    def test_holding_process_is_highlighted_with_its_holds(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-23: selecting a hold highlights its process; End keeps one name."""
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)
        tree = window.tree
        assert isinstance(tree, ResultsTree)

        end = window.findChild(QPushButton, "danger")
        grouped = [item.text(0) for item in tree.grouped_items()]

        assert end is not None
        assert end.text().replace("&", "") == "End process"
        assert end.isEnabled()
        assert grouped == ["WINWORD.EXE"]

    def test_ends_several_selected_processes(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-24: several processes can be selected and ended together."""
        open_on(qtbot, window, FILE)
        window.tree.selectAll()
        end = window.findChild(QPushButton, "danger")
        assert end is not None
        label = end.text().replace("&", "")

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.keyClick(window, Qt.Key.Key_Delete)

        assert label == "End processes (2)"
        assert sorted(machine.processes.terminated) == [100, 200]
        assert "explorer.exe (PID 200" in machine.prompts.questions[0]
        assert "WINWORD.EXE (PID 100" in machine.prompts.questions[0]

    def test_expand_and_collapse_all(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-25: one click (or Ctrl+Minus and Ctrl+Plus) collapses or expands all."""
        open_on(qtbot, window, FILE)
        collapse = window.findChild(QToolButton, "collapseAll")
        expand = window.findChild(QToolButton, "expandAll")
        assert collapse is not None
        assert expand is not None
        tops = [
            window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())
        ]

        qtbot.mouseClick(collapse, Qt.MouseButton.LeftButton)
        collapsed = [item.isExpanded() for item in tops if item is not None]
        qtbot.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        expanded = [item.isExpanded() for item in tops if item is not None]

        assert collapsed == [False, False]
        assert expanded == [True, True]

    def test_copy_one_value_or_a_whole_process(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-26: copy a single cell, or a process with every hold, by name."""
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)
        menu = {a.text(): a for a in window.context_menu(column=4).actions()}

        menu["Copy cell"].trigger()
        path = QGuiApplication.clipboard().text()
        menu["Copy WINWORD.EXE with all 1 holds"].trigger()
        whole = QGuiApplication.clipboard().text()

        assert path == FILE
        assert whole.startswith("WINWORD.EXE (PID 100")
        assert "Open handle" in whole

    def test_remove_one_target(self, qtbot: QtBot, window: MainWindow) -> None:
        """UX-27: each item has its own remove button."""
        open_on(qtbot, window, FILE, r"C:\free\notes.docx")
        remove = next(
            b
            for b in window.findChildren(QToolButton, "chipRemove")
            if b.accessibleName() == "Remove report.docx"
        )

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.mouseClick(remove, Qt.MouseButton.LeftButton)

        assert window.targets == (r"C:\free\notes.docx",)

    def test_drop_overlay_says_what_will_happen(
        self, window: MainWindow, tmp_path: Path
    ) -> None:
        """UX-28: dragging over the window shows what a drop would add."""
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls(
            [
                QUrl.fromLocalFile(str(tmp_path / "a.txt")),
                QUrl.fromLocalFile(str(tmp_path)),
            ]
        )
        enter = QDragEnterEvent(
            QPoint(20, 20).toPointF(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

        window.dragEnterEvent(enter)
        shown = window.drop_overlay_text
        window.dragLeaveEvent(QDragLeaveEvent())

        assert shown == "Add 1 file and 1 folder"
        assert window.drop_overlay_text is None

    @pytest.mark.skipif(
        sys.platform != "win32", reason="taskbar identity is Windows-only"
    )
    def test_taskbar_identity(self) -> None:
        """UX-29: Unlatch has its own taskbar group, not pythonw.exe's."""
        GuiApplication.set_taskbar_identity()

        assert GuiApplication.taskbar_identity() == APP_USER_MODEL_ID


class TestRoundThree:
    """Promises added after the 0.5.0 review."""

    def test_left_arrow_goes_to_the_process_in_one_press(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-31: Left moves from a hold to its process at once, from any cell."""
        open_on(qtbot, window, FILE)
        collapse = window.findChild(QToolButton, "collapseAll")
        expand = window.findChild(QToolButton, "expandAll")
        assert collapse is not None
        assert expand is not None
        qtbot.mouseClick(collapse, Qt.MouseButton.LeftButton)
        qtbot.mouseClick(expand, Qt.MouseButton.LeftButton)
        select_first_hold(window, 100)
        tree = window.tree
        current = tree.currentItem()
        assert current is not None
        tree.setCurrentItem(current, 4)
        tree.setFocus()

        qtbot.keyClick(tree, Qt.Key.Key_Left)
        parent = tree.currentItem()
        qtbot.keyClick(tree, Qt.Key.Key_Left)
        collapsed = parent is not None and not parent.isExpanded()
        qtbot.keyClick(tree, Qt.Key.Key_Right)

        assert parent is not None
        assert parent.text(0) == "WINWORD.EXE", "one press reaches the process"
        assert collapsed, "a second Left collapses the process"
        assert parent.isExpanded(), "Right expands it again"

    def test_overflow_chip_ends_the_first_line(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-32: extra items collapse into +N more at the end of the same line."""
        paths = [rf"C:\work\notes-{n:02}.docx" for n in range(1, 30)]
        open_on(qtbot, window, *paths)
        strip = window.findChild(ChipStrip)
        assert strip is not None
        chips = [c for c in strip.findChildren(QFrame, "chip") if c.isVisible()]

        assert strip.more.isVisible()
        assert strip.overflow_names
        assert strip.more.text() == f"+{len(strip.overflow_names)} more"
        line = strip.more.geometry().center().y()
        assert all(abs(chip.geometry().center().y() - line) <= 2 for chip in chips)
        assert strip.more.geometry().right() <= strip.width()
        assert [a.text() for a in strip.more.menu().actions()] == [
            f"Remove {name}" for name in strip.overflow_names
        ]
        assert len(strip.visible_names) + len(strip.overflow_names) == len(paths)


class TestRoundFour:
    """Promises added after the 0.5.1 review."""

    def test_list_gets_most_of_the_window(self, qtbot: QtBot, machine: Machine) -> None:
        """UX-33: in a 920 x 600 window the list shows at least 14 rows."""
        for index in range(40):
            pid = 1000 + index
            machine.processes.running[pid] = identity(pid, f"app{index}.exe")
            machine.handles.names[(pid, 4)] = FILE
        machine.hidden = {7}
        window = MainWindow(machine.services())
        qtbot.addWidget(window)
        window.resize(920, 600)
        window.show()
        qtbot.waitExposed(window)
        open_on(qtbot, window, FILE, r"C:\free\notes.docx")
        tree = window.tree
        first = tree.topLevelItem(0)
        assert first is not None

        rows = tree.viewport().height() // tree.visualItemRect(first).height()

        assert rows >= 14, f"only {rows} rows fit"
        assert window.statusBar().isVisible() is False, "no empty status line"


class TestRoundFive:
    """Promises added after the 0.6.0 review."""

    def test_restart_as_administrator_is_a_button(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-34: the elevation remedy is an outlined button, not link text."""
        open_on(qtbot, window, FILE)
        button = window.findChild(QPushButton, "elevate")

        assert button is not None, "no Restart as administrator button"
        assert button.text() == "Restart as administrator"
        assert button.isVisible()
        rule = window.styleSheet().split("QPushButton#elevate {", 1)[1].split("}")[0]
        assert "border-color" in rule, "the button needs a visible outline"

    def test_hold_rows_show_handle_value_and_access(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-35: identical paths are told apart by handle value and access."""
        machine.handles.names[(100, 0x44)] = FILE
        machine.handles.access[(100, 0x40)] = 0x0012_019F
        machine.handles.access[(100, 0x44)] = 0x0010_0080
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)
        first = window.tree.currentItem()
        assert first is not None
        parent = first.parent()
        assert parent is not None

        rows = [
            (child.text(0), child.text(3), child.text(4))
            for child in (parent.child(n) for n in range(parent.childCount()))
            if child is not None
        ]

        assert rows == [
            ("Handle 0x40", "Read, write", FILE),
            ("Handle 0x44", "Attributes only", FILE),
        ]
        assert "mask 0x0012019F" in first.toolTip(4)
        assert "sharing mode" in first.toolTip(0)

    def test_copy_details_copies_everything_known(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-35: Copy details puts the full hold details on the clipboard."""
        machine.handles.access[(100, 0x40)] = 0x0012_019F
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)
        menu = {a.text(): a for a in window.context_menu(column=4).actions()}

        menu["Copy details"].trigger()

        text = QGuiApplication.clipboard().text()
        assert text.startswith(f"{FILE}\nOpen handle 0x40 in WINWORD.EXE"), text
        assert "Write data or add file" in text

    def test_close_handle_explains_what_happens(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-36: Close handle explains what it does and risks, in menu and dialog."""
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)
        menu = window.context_menu(column=4)
        action = {a.text(): a for a in menu.actions()}["Close this handle (advanced)…"]

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            action.trigger()

        assert menu.toolTipsVisible()
        assert "without telling the program" in action.toolTip()
        title, text, button = machine.prompts.questions[0].split("|")
        assert (title, button) == ("Close handle", "Close handle")
        assert text.startswith(f"Close handle 0x40 on {FILE} in WINWORD.EXE")
        assert "Ending the process is the safer choice." in text

    def test_unavailable_close_handle_says_why(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-39: Close handle on a module or program file names the reason."""
        open_on(qtbot, window, FILE)
        select_first_hold(window, 200)
        menu = window.context_menu(column=4)
        actions = {a.text(): a for a in menu.actions()}

        action = actions["Close handle: not possible for a loaded module"]

        assert "Close this handle (advanced)…" not in actions
        assert not action.isEnabled()
        assert menu.toolTipsVisible()
        assert "has no handle to close" in action.toolTip()
        assert "End the process to free it." in action.toolTip()

    def test_process_details_show_command_line_and_more(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-40: a process's details show in its tooltip, a dialog, and a copy."""
        machine.processes.details[100] = ProcessDetails(
            command_line=r'WINWORD.EXE "C:\work\report.docx"',
            working_dir=r"C:\work",
            parent_pid=4,
            parent_name="explorer.exe",
        )
        open_on(qtbot, window, FILE)
        select_process(window, 100)
        item = window.tree.currentItem()
        assert item is not None
        menu = {a.text(): a for a in window.context_menu(column=1).actions()}

        menu["Process details…"].trigger()
        menu["Copy details"].trigger()

        title, rows = machine.prompts.shown[0]
        facts = dict(rows)
        assert title == "WINWORD.EXE (PID 100) - Details"
        assert facts["Command Line"] == r'WINWORD.EXE "C:\work\report.docx"'
        assert facts["Working Folder"] == r"C:\work"
        assert facts["Parent"] == "explorer.exe (PID 4)"
        assert "Command Line: WINWORD.EXE" in item.toolTip(2)
        copied = QGuiApplication.clipboard().text()
        assert copied.startswith("Process: WINWORD.EXE (PID 100)\n"), copied
        assert r"Working Folder: C:\work" in copied

    def test_alt_enter_opens_process_details(
        self, qtbot: QtBot, window: MainWindow, machine: Machine
    ) -> None:
        """UX-40: Alt+Enter opens the details of the selected process."""
        open_on(qtbot, window, FILE)
        select_first_hold(window, 100)

        qtbot.keyClick(window.tree, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)

        assert [title for title, _ in machine.prompts.shown] == [
            "WINWORD.EXE (PID 100) - Details"
        ]

    def test_narrow_window_cuts_text_cleanly(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-37: at the minimum width, one-line texts end in an ellipsis."""
        open_on(qtbot, window, FILE)
        window.resize(window.minimumWidth(), window.minimumHeight())
        qtbot.wait(50)

        for name in ("headline", "summaryDetail"):
            label = window.findChild(QLabel, name)
            assert label is not None, name
            assert label.height() >= label.fontMetrics().height(), f"{name} clipped"
            assert label.width() >= 40, f"{name} squeezed out"
            card = label.parentWidget()
            assert card is not None
            right = label.mapTo(card, QPoint(label.width(), 0)).x()
            assert right <= card.width(), f"{name} runs past its card"
        note = window.findChild(QFrame, "elevationBanner")
        assert note is not None
        text = note.findChildren(QLabel)[-1]
        assert text.height() >= text.fontMetrics().height(), "hidden note clipped"
        if text.fontMetrics().horizontalAdvance(text.text()) > text.width():
            assert text.text() in text.toolTip(), "cut text must be in the tooltip"
