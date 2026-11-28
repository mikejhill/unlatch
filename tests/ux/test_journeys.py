"""UX journeys: each test proves one row of docs/design/ux-contract.md.

The window runs with the real scan engine core over a fake machine, so these
journeys run on any OS (offscreen on Linux CI) and assert only on what the
user can see or do.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDropEvent, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, identity
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder, SourceResult
from unlatch.core.matching import TargetMatcher, TargetSpec, WindowsPath
from unlatch.exceptions import PlatformError, TargetError
from unlatch.gui.icons import Glyph
from unlatch.gui.theme import DARK, LIGHT
from unlatch.gui.widgets import SplitButton
from unlatch.gui.window import MainWindow, Page, WindowServices
from unlatch.models import ScanReport

pytestmark = pytest.mark.ux

SCAN_MS = 10_000
Snapshot = Callable[[QWidget, str], None]


@dataclass
class RecordingPrompts:
    """Prompts that answer from a script and record what was asked."""

    answer: bool = True
    questions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def confirm(self, parent: QWidget, title: str, text: str, action: str) -> bool:
        """Record the question and return the scripted answer."""
        del parent
        self.questions.append(f"{title}|{text}|{action}")
        return self.answer

    def error(self, parent: QWidget, title: str, text: str) -> None:
        """Record the error."""
        del parent, title
        self.errors.append(text)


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
        )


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
            ("WINWORD.EXE", "100", r"PC\me", ["Open handle"]),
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
        assert "3 hidden" in standard.summary_detail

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
            menu["Release its handles"].trigger()

        assert module_menu["Release its handles"] is False
        assert "may lose data, misbehave, or crash" in machine.prompts.questions[0]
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
        """UX-15: Ctrl+C copies the selection, or the whole report."""
        open_on(qtbot, window, FILE)
        clipboard = QGuiApplication.clipboard()

        qtbot.keyClick(window.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        whole = clipboard.text()
        select_process(window, 100)
        qtbot.keyClick(window.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        single = clipboard.text()

        assert whole.startswith(f"{FILE} is held by 2 processes.")
        assert single == f"WINWORD.EXE (PID 100, PC\\me)\n  Open handle  {FILE}\n"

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
        """UX-18: the empty state offers both ways to add, and nothing else."""
        buttons = [
            button.text()
            for button in window.findChildren(QPushButton)
            if button.isVisible()
        ]

        assert buttons == ["Add files…", "Add folder…"]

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


class TestAddButton:
    """The Add control is a split button."""

    def test_main_part_adds_files(
        self, qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """UX-21: clicking the main part goes straight to picking files."""
        open_on(qtbot, window, r"C:\free\notes.docx")
        monkeypatch.setattr(
            QFileDialog, "getOpenFileNames", lambda *_args: ([FILE], "")
        )
        split = window.findChild(SplitButton)
        assert split is not None

        with qtbot.waitSignal(window.report_shown, timeout=SCAN_MS):
            qtbot.mouseClick(split.main, Qt.MouseButton.LeftButton)

        assert window.targets == (r"C:\free\notes.docx", FILE)

    @pytest.mark.parametrize("open_with", ["click", "alt+down"])
    def test_chevron_opens_menu_of_add_choices(
        self,
        qtbot: QtBot,
        window: MainWindow,
        monkeypatch: pytest.MonkeyPatch,
        open_with: str,
    ) -> None:
        """UX-21: the chevron, or Alt+Down, offers files and folders below it."""
        open_on(qtbot, window, r"C:\free\notes.docx")
        split = window.findChild(SplitButton)
        assert split is not None
        shown: list[tuple[list[str], QPoint]] = []
        monkeypatch.setattr(
            split.menu,
            "exec",
            lambda point: shown.append(
                ([a.text() for a in split.menu.actions()], point)
            ),
        )

        if open_with == "click":
            qtbot.mouseClick(split.chevron, Qt.MouseButton.LeftButton)
        else:
            split.main.setFocus()
            qtbot.keyClick(split, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)

        assert len(shown) == 1
        actions, point = shown[0]
        assert actions == ["Add &files…", "Add f&older…"]
        assert point == split.mapToGlobal(QPoint(0, split.height()))

    def test_parts_are_separate_click_targets(
        self, qtbot: QtBot, window: MainWindow
    ) -> None:
        """UX-21: the two parts are distinct buttons with their own names."""
        open_on(qtbot, window, FILE)
        split = window.findChild(SplitButton)
        assert split is not None

        assert split.main.text() == "Add files…"
        assert split.chevron.accessibleName() == "More add files options"
        assert split.main.geometry().right() < split.chevron.geometry().left()
