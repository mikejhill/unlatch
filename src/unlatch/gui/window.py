"""The main window: targets, the answer, the holding programs, and actions."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Protocol, override

from PySide6.QtCore import QEvent, QFileInfo, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileIconProvider,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from unlatch import APP_NAME
from unlatch.core.access import FileAccess
from unlatch.core.matching import TargetSpec, WindowsPath
from unlatch.exceptions import AppError
from unlatch.gui.icons import Glyph, Icons
from unlatch.gui.overlay import DropOverlay
from unlatch.gui.pickers import Pickers
from unlatch.gui.prompts import DialogPrompts, Prompts
from unlatch.gui.results import ResultsTree
from unlatch.gui.scanner import ScanController, ScanFunction
from unlatch.gui.targets import TargetCard
from unlatch.gui.theme import Theme
from unlatch.gui.widgets import GlyphLabel, StatePage, SummaryCard
from unlatch.models import Hold, HoldingProcess, HoldKind, ScanReport
from unlatch.output import ReportFormatter

logger = logging.getLogger(__name__)

PROCESS_ROLE = Qt.ItemDataRole.UserRole
HOLD_ROLE = Qt.ItemDataRole.UserRole + 1
COLUMNS = ("Process", "PID", "User", "Access", "Holds")
ACCESS_COLUMN = 3
PATH_COLUMN = 4
NAMES_IN_PROMPT = 5  # processes named in the End process prompt
PROCESS_CELLS = ("process name", "PID", "user", "", "hold count")
HOLD_CELLS = ("handle", "", "", "access", "path")
CLOSE_HANDLE_HELP = (
    "Closes the handle inside the program, as if the program had closed "
    "it, without telling the program. The item is then free unless "
    "something else holds it. The program still thinks the item is open: "
    "its next use of the handle fails, or reaches a different file if "
    "Windows reuses the number, so it may lose unsaved work, damage the "
    "file, or crash. Ending the process is the safer choice."
)
NO_HANDLE_REASONS = {
    HoldKind.IMAGE: (
        "Close handle: not possible for a program file",
        "A program file has no handle to close. Windows maps a running "
        "program's file into its memory and keeps it locked until the process "
        "ends. End the process to free it.",
    ),
    HoldKind.MODULE: (
        "Close handle: not possible for a loaded module",
        "A loaded module (DLL) has no handle to close. Windows maps it into the "
        "program's memory and keeps it locked until the program unloads it or "
        "ends. End the process to free it.",
    ),
}
NO_HANDLES_REASON = (
    "Close handles: it holds no open handles",
    "None of its holds is an open handle. Program files and loaded modules are "
    "mapped into the program's memory, not opened through a handle, so only "
    "ending the process frees them.",
)


class Actions(Protocol):
    """The verified actions the window can take."""

    def end_process(self, process: HoldingProcess) -> None:
        """End a process."""

    def release(self, process: HoldingProcess, hold: Hold) -> None:
        """Close one handle."""


@dataclass(frozen=True, slots=True)
class WindowServices:
    """Everything the window needs from the outside world."""

    scan: ScanFunction
    actions: Actions
    resolve: Callable[[str], TargetSpec]
    elevated: bool
    relaunch_elevated: Callable[[Sequence[str]], None] | None = None
    prompts: Prompts = field(default_factory=DialogPrompts)
    open_url: Callable[[QUrl], bool] = QDesktopServices.openUrl
    pick: Callable[[QWidget], list[str]] = Pickers.pick


class Page:
    """Indices of the stacked content pages."""

    EMPTY = 0
    SCANNING = 1
    FREE = 2
    RESULTS = 3
    ERROR = 4


class MainWindow(QMainWindow):
    """Shows who holds the targets and lets the user free them."""

    report_shown = Signal(object)  # ScanReport, after the view updates

    def __init__(self, services: WindowServices, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._services = services
        self._specs: list[TargetSpec] = []
        self._report: ScanReport | None = None
        self._notice = ""
        self._palette = Theme.current()
        self._icons = QFileIconProvider()
        self._scanner = ScanController(services.scan, self)
        self._scanner.started.connect(self._on_scan_started)
        self._scanner.finished.connect(self._show_report)
        self._scanner.failed.connect(self._show_error)
        self.setAcceptDrops(True)
        self.resize(920, 600)
        self.setMinimumSize(640, 440)
        self._build()
        self._apply_theme()
        self._show_empty()
        self._update_title()
        hints = QGuiApplication.styleHints()
        # A bound slot (not a lambda) is disconnected when the window is destroyed
        hints.colorSchemeChanged.connect(self._on_color_scheme_changed)

    # Public API

    @property
    def targets(self) -> tuple[str, ...]:
        """Displayed paths of the current targets."""
        return tuple(spec.target.path for spec in self._specs)

    @property
    def report(self) -> ScanReport | None:
        """The report on screen, if any."""
        return self._report

    @property
    def headline(self) -> str:
        """The one-sentence answer at the top of the window."""
        return self._summary.headline.text()

    @property
    def summary_detail(self) -> str:
        """The line under the headline: counts, timing, and anything skipped."""
        return self._summary.detail.text()

    @property
    def hidden_note(self) -> str | None:
        """The note about hidden processes, or None when it is not shown."""
        banner = self._summary.banner
        return self._summary.banner_text.text() if banner.isVisibleTo(self) else None

    @property
    def drop_overlay_text(self) -> str | None:
        """What the drop overlay says, or None while no drag is over the window."""
        return self._overlay.title.text() if self._overlay.isVisibleTo(self) else None

    @property
    def status_glyph(self) -> Glyph | None:
        """The status icon beside the answer, or None while it is hidden."""
        return self._summary.icon.glyph if self._summary.isVisible() else None

    @property
    def tree(self) -> QTreeWidget:
        """The results tree."""
        return self._tree

    def current_page(self) -> int:
        """Index of the visible content page (see :class:`Page`)."""
        return self._pages.currentIndex()

    def add_paths(self, paths: Sequence[str]) -> None:
        """Add targets and rescan; invalid paths are reported in the status bar."""
        known = {WindowsPath.key(path) for path in self.targets}
        problems = []
        for path in paths:
            try:
                spec = self._services.resolve(path)
            except AppError as err:
                problems.append(str(err))
                continue
            key = WindowsPath.key(spec.target.path)
            if key not in known:
                known.add(key)
                self._specs.append(spec)
        self._refresh_targets()
        self._notice = "; ".join(problems)
        self.refresh()

    def refresh(self) -> None:
        """Scan the current targets again."""
        if not self._specs:
            self._report = None
            self._tree.clear()
            self._show_empty()
            notice = self._take_notice()
            if notice:
                self.statusBar().showMessage(notice, 10_000)
            return
        self._scanner.request(self._specs)

    # Layout

    def _build(self) -> None:
        """Create the widgets."""
        central = QWidget(self)
        central.setObjectName("central")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 10, 12, 8)
        layout.setSpacing(8)
        self._target_card = TargetCard(central)
        self._target_card.add_requested.connect(self._add)
        self._target_card.remove_requested.connect(self._remove_target)
        self._target_card.clear_requested.connect(self._clear_targets)
        layout.addWidget(self._target_card)
        self._summary = SummaryCard(central)
        self._summary.refresh_button.clicked.connect(self.refresh)
        self._summary.elevate_button.clicked.connect(self._restart_elevated)
        self._summary.elevate_button.setEnabled(
            self._services.relaunch_elevated is not None
        )
        layout.addWidget(self._summary)
        self._toolbar = self._build_toolbar()
        layout.addWidget(self._toolbar)
        self._pages = QStackedWidget(central)
        self._pages.addWidget(self._build_empty_page())
        self._pages.addWidget(self._build_scanning_page())
        self._free_page = StatePage(
            Glyph.UNLOCKED, "Free to rename, move, or delete", ""
        )
        self._pages.addWidget(self._free_page)
        self._pages.addWidget(self._build_tree())
        self._error_page = StatePage(Glyph.ALERT, "The check failed", "")
        retry = QPushButton("Try again", self._error_page)
        retry.clicked.connect(self.refresh)
        self._error_page.add_button(retry)
        self._pages.addWidget(self._error_page)
        layout.addWidget(self._pages, 1)
        self.setCentralWidget(central)
        self._overlay = DropOverlay(central)
        self._build_actions()
        # The status bar takes a line only while it has something to say
        status = self.statusBar()
        status.setSizeGripEnabled(False)
        status.messageChanged.connect(lambda text: status.setVisible(bool(text)))
        status.hide()

    def _build_toolbar(self) -> QWidget:
        """Filter and End process, shown with the results."""
        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._filter = QLineEdit(bar)
        self._filter.setPlaceholderText("Filter by process, user, or path (Ctrl+F)")
        self._filter.setClearButtonEnabled(True)
        self._filter.textChanged.connect(self._apply_filter)
        self._filter_icon = self._filter.addAction(
            QIcon(), QLineEdit.ActionPosition.LeadingPosition
        )
        row.addWidget(self._filter, 1)
        self._expand_button = self._tool_button(
            bar, "expandAll", "Expand all (Ctrl+Plus)", self._expand_all
        )
        self._collapse_button = self._tool_button(
            bar, "collapseAll", "Collapse all (Ctrl+Minus)", self._collapse_all
        )
        row.addWidget(self._expand_button)
        row.addWidget(self._collapse_button)
        self._end_button = QPushButton("&End process", bar)
        self._end_button.setObjectName("danger")
        self._end_button.setToolTip(
            "End the process that holds each selected item (Delete)"
        )
        self._end_button.setEnabled(False)
        self._end_button.clicked.connect(self._end_selected)
        row.addWidget(self._end_button)
        return bar

    @staticmethod
    def _tool_button(
        parent: QWidget, name: str, tip: str, slot: Callable[[], None]
    ) -> QToolButton:
        """An icon-only button with a tooltip and an accessible name."""
        button = QToolButton(parent)
        button.setObjectName(name)
        button.setToolTip(tip)
        button.setAccessibleName(tip.split(" (", maxsplit=1)[0])
        button.clicked.connect(slot)
        return button

    def _build_empty_page(self) -> StatePage:
        """The first thing a user sees with nothing to check."""
        page = StatePage(
            Glyph.DROP,
            "Drop files or folders here",
            "Unlatch shows which processes hold them and lets you free them.",
        )
        add = QPushButton("Add files or folders…", page)
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        page.add_button(add)
        self._empty_page = page
        return page

    def _build_scanning_page(self) -> QWidget:
        """Busy indicator shown while a check runs."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        label = QLabel("Checking open files and loaded modules…", page)
        label.setObjectName("pageDetail")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        bar = QProgressBar(page)
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setFixedWidth(240)
        layout.addWidget(bar, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(2)
        return page

    def _build_tree(self) -> QTreeWidget:
        """Results: one row per process, one child row per hold."""
        tree = ResultsTree(self)
        tree.setObjectName("results")
        tree.setColumnCount(len(COLUMNS))
        tree.setHeaderLabels(list(COLUMNS))
        tree.setUniformRowHeights(True)
        tree.setIndentation(18)
        tree.setIconSize(QSize(16, 16))
        tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(self._show_context_menu)
        tree.itemSelectionChanged.connect(self._update_buttons)
        tree.setAccessibleName("Processes holding the files")
        header = tree.header()
        header.setStretchLastSection(True)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        for column in range(len(COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self._tree = tree
        return tree

    def _build_actions(self) -> None:
        """Window-wide keyboard shortcuts."""
        bindings: list[
            tuple[QKeySequence | QKeySequence.StandardKey, Callable[[], None]]
        ]
        bindings = [
            (QKeySequence(Qt.Key.Key_F5), self.refresh),
            (QKeySequence.StandardKey.Find, self._focus_filter),
            (QKeySequence(Qt.Key.Key_Delete), self._end_selected),
            (QKeySequence.StandardKey.Open, self._add),
            (QKeySequence("Ctrl++"), self._expand_all),
            (QKeySequence("Ctrl+="), self._expand_all),
            (QKeySequence("Ctrl+-"), self._collapse_all),
            (QKeySequence.StandardKey.Copy, self._copy_selection),
            (QKeySequence("Alt+Return"), self._show_details),
            (QKeySequence(Qt.Key.Key_Escape), self._clear_filter_or_close),
        ]
        for sequence, handler in bindings:
            action = QAction(self)
            action.setShortcut(sequence)
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(handler)
            self.addAction(action)

    # Theme

    def _apply_theme(self) -> None:
        """Style the window and tint every icon for the current color scheme."""
        palette = self._palette = Theme.current()
        self.setStyleSheet(Theme.style_sheet(palette))
        self._summary.retint(palette)
        self._empty_page.retint(palette.accent)
        self._free_page.retint(palette.success)
        self._error_page.retint(palette.danger)
        self._filter_icon.setIcon(Icons.icon(Glyph.SEARCH, palette.muted))
        self._summary.refresh_button.setIcon(Icons.icon(Glyph.REFRESH, palette.text))
        self._target_card.add_button.setIcon(Icons.icon(Glyph.ADD, palette.text))
        self._target_card.set_targets(self._specs, palette)
        self._expand_button.setIcon(Icons.icon(Glyph.EXPAND, palette.text))
        self._tree.set_group_color(palette.group)
        self._collapse_button.setIcon(Icons.icon(Glyph.COLLAPSE, palette.text))
        self._end_button.setIcon(QIcon())
        for page in self.findChildren(GlyphLabel):
            page.update()

    def _on_color_scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        """Restyle for the new Windows color scheme."""
        del scheme
        self._apply_theme()

    @override
    def changeEvent(self, event: QEvent) -> None:
        """Follow Windows when the app color scheme changes."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ThemeChange and Theme.current() != self._palette:
            self._apply_theme()

    # Scan results

    def _show_empty(self) -> None:
        """Nothing to check: only the invitation is visible."""
        self._pages.setCurrentIndex(Page.EMPTY)
        self._target_card.setVisible(False)
        self._summary.setVisible(False)
        self._toolbar.setVisible(False)

    def _on_scan_started(self) -> None:
        """Show progress unless results are already on screen."""
        self._summary.refresh_button.setEnabled(False)
        self._summary.setVisible(True)
        if self._pages.currentIndex() != Page.RESULTS:
            self._pages.setCurrentIndex(Page.SCANNING)
            self._toolbar.setVisible(False)
            self._summary.show_status(Glyph.REFRESH, "Checking…", "", self._palette)
        self._summary.banner.setVisible(not self._services.elevated)

    def _show_report(self, report: ScanReport) -> None:
        """Populate the summary and the list, or show the free state."""
        self._report = report
        self._summary.refresh_button.setEnabled(True)
        selected = self._selected_pid()
        self._tree.clear()
        for process in report.processes:
            self._tree.addTopLevelItem(self._process_item(process))
        self._tree.expandAll()
        self._restore_selection(selected)
        self._apply_filter(self._filter.text())
        self._pages.setCurrentIndex(Page.FREE if report.is_free else Page.RESULTS)
        self._toolbar.setVisible(not report.is_free)
        glyph = Glyph.UNLOCKED if report.is_free else Glyph.LOCKED
        self._summary.show_status(
            glyph,
            ReportFormatter.headline(report, short=True),
            self._detail_text(report),
            self._palette,
        )
        self._summary.banner.setVisible(not report.elevated)
        self._summary.set_hidden(report.inaccessible)
        hidden = ReportFormatter.visibility_note(report) is not None
        self._free_page.detail.setText(
            "No process this window can see has it open. Hidden processes "
            "could still hold it."
            if hidden
            else "No running process has it open."
        )
        notice = self._take_notice()
        if notice:
            self.statusBar().showMessage(notice, 10_000)
        else:
            self.statusBar().clearMessage()
        self._update_buttons()
        self.report_shown.emit(report)

    def _show_error(self, message: str) -> None:
        """Show the error page."""
        self._summary.refresh_button.setEnabled(True)
        self._error_page.detail.setText(message)
        self._pages.setCurrentIndex(Page.ERROR)
        self._toolbar.setVisible(False)
        # The error page carries the message; a second copy above it is noise
        self._summary.show_status(Glyph.ALERT, "The check failed", "", self._palette)
        self._summary.setVisible(False)

    def _take_notice(self) -> str:
        """Return and clear the pending notice about rejected paths."""
        notice, self._notice = self._notice, ""
        return notice

    def _process_item(self, process: HoldingProcess) -> QTreeWidgetItem:
        """Build a process row with one child per hold."""
        identity = process.identity
        count = len(process.holds)
        summary = f"{count} hold{'s' if count != 1 else ''}"
        item = QTreeWidgetItem(
            [identity.name, str(identity.pid), identity.user or "", "", summary]
        )
        item.setData(0, PROCESS_ROLE, process)
        font = QFont(item.font(0))
        font.setBold(True)
        item.setFont(0, font)
        item.setIcon(0, self._process_icon(identity.exe))
        tip = ReportFormatter.process_details(process)
        for column in range(len(COLUMNS)):
            item.setToolTip(column, tip)
        for hold in process.holds:
            label = (
                f"Handle {hold.handle_text}"
                if hold.kind is HoldKind.HANDLE and hold.handle is not None
                else hold.kind.label
            )
            access = FileAccess.summary(hold.access)
            child = QTreeWidgetItem([label, "", "", access, hold.path])
            child.setData(0, PROCESS_ROLE, process)
            child.setData(0, HOLD_ROLE, hold)
            child.setForeground(0, self._muted_brush())
            child.setForeground(ACCESS_COLUMN, self._muted_brush())
            details = ReportFormatter.hold_details(process, hold)
            for column in range(len(COLUMNS)):
                child.setToolTip(column, details)
            item.addChild(child)
        return item

    def _muted_brush(self) -> QColor:
        """The secondary text color."""
        return QColor(self._palette.muted)

    def _process_icon(self, exe: str | None) -> QIcon:
        """The program's own icon, or a generic one."""
        if exe is not None:
            icon = self._icons.icon(QFileInfo(exe))
            if not icon.isNull():
                return icon
        return self._icons.icon(QFileIconProvider.IconType.File)

    @staticmethod
    def _detail_text(report: ScanReport) -> str:
        """Counts and timing, then any handles that could not be checked."""
        processes = len(report.processes)
        parts = []
        if processes:
            parts.append(f"{processes} process{'es' if processes != 1 else ''}")
            parts.append(
                f"{report.hold_count} hold{'s' if report.hold_count != 1 else ''}"
            )
        parts.append(f"checked in {report.duration:.2f} s")
        parts.extend(report.warnings)
        return " · ".join(parts)

    # Selection and filtering

    def selected_processes(self) -> list[HoldingProcess]:
        """Each distinct process with a selected row, in list order."""
        found: dict[int, HoldingProcess] = {}
        for item in self._tree.selectedItems():
            process = item.data(0, PROCESS_ROLE)
            if isinstance(process, HoldingProcess):
                found.setdefault(process.pid, process)
        return list(found.values())

    def selected_process(self) -> HoldingProcess | None:
        """The process for the current row, if any."""
        item = self._current_item()
        process = item.data(0, PROCESS_ROLE) if item is not None else None
        return process if isinstance(process, HoldingProcess) else None

    def _current_item(self) -> QTreeWidgetItem | None:
        """The focused row if it is selected, else the first selected row."""
        current = self._tree.currentItem()
        if current is not None and current.isSelected():
            return current
        items = self._tree.selectedItems()
        return items[0] if items else None

    def _selected_hold(self) -> Hold | None:
        """The hold for the current child row, if any."""
        item = self._current_item()
        hold = item.data(0, HOLD_ROLE) if item is not None else None
        return hold if isinstance(hold, Hold) else None

    def _selected_pid(self) -> int | None:
        """PID of the selection, to restore it after a rescan."""
        process = self.selected_process()
        return process.pid if process else None

    def _restore_selection(self, pid: int | None) -> None:
        """Reselect the process with ``pid`` if it is still listed."""
        if pid is None:
            return
        for index in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(index)
            process = item.data(0, PROCESS_ROLE) if item else None
            if item and isinstance(process, HoldingProcess) and process.pid == pid:
                self._tree.setCurrentItem(item)
                return

    def _apply_filter(self, text: str) -> None:
        """Hide processes whose name, PID, user, and holds all miss ``text``."""
        columns = range(len(COLUMNS))
        needle = text.strip().casefold()
        for index in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(index)
            if item is None:
                continue
            children = (item.child(row) for row in range(item.childCount()))
            haystack = " ".join(
                [item.text(column) for column in columns]
                + [
                    child.text(column)
                    for child in children
                    if child is not None
                    for column in columns
                ]
            ).casefold()
            item.setHidden(bool(needle) and needle not in haystack)

    def _update_buttons(self) -> None:
        """Enable End process; count the processes when there are several."""
        count = len(self.selected_processes())
        self._end_button.setEnabled(count > 0)
        self._end_button.setText(
            f"&End processes ({count})" if count > 1 else "&End process"
        )

    def _expand_all(self) -> None:
        """Show every hold."""
        self._tree.expandAll()

    def _collapse_all(self) -> None:
        """Show only the processes."""
        self._tree.collapseAll()

    # Targets

    def _refresh_targets(self) -> None:
        """Show the targets in the target card and the title."""
        self._update_title()
        self._target_card.set_targets(self._specs, self._palette)

    def _update_title(self) -> None:
        """Window title names the target."""
        if not self._specs:
            self.setWindowTitle(APP_NAME)
            return
        name = ReportFormatter.leaf_name(self._specs[0].target.path)
        more = f" and {len(self._specs) - 1} more" if len(self._specs) > 1 else ""
        self.setWindowTitle(f"{name}{more} - {APP_NAME}")

    def _add(self) -> None:
        """Pick files and folders and add them."""
        paths = self._services.pick(self)
        if paths:
            self.add_paths(paths)

    def _remove_target(self, index: int) -> None:
        """Stop checking one target."""
        if 0 <= index < len(self._specs):
            del self._specs[index]
        self._refresh_targets()
        self.refresh()

    def _clear_targets(self) -> None:
        """Stop checking every target."""
        self._specs.clear()
        self._refresh_targets()
        self.refresh()

    # Actions

    def _end_selected(self) -> None:
        """Confirm, then end every process behind the selection."""
        processes = self.selected_processes()
        if not processes:
            return
        if len(processes) == 1:
            title = "End process"
            question = f"End {ReportFormatter.process_title(processes[0])}?"
            action = "End process"
        else:
            title = "End processes"
            names = [ReportFormatter.process_title(p) for p in processes]
            listed = names[:NAMES_IN_PROMPT]
            if len(names) > NAMES_IN_PROMPT:
                listed.append(f"and {len(names) - NAMES_IN_PROMPT} more")
            question = f"End {len(processes)} processes?\n\n" + "\n".join(listed)
            action = f"End {len(processes)} processes"
        confirmed = self._services.prompts.confirm(
            self,
            title,
            f"{question}\n\nAny unsaved work in "
            f"{'it' if len(processes) == 1 else 'them'} will be lost.",
            action,
        )
        if confirmed:
            self._run_action(partial(self._end_processes, processes))

    def _end_processes(self, processes: Sequence[HoldingProcess]) -> None:
        """End each process; report every failure together.

        Raises:
            AppError: One or more processes could not be ended.
        """
        failures = []
        for process in processes:
            try:
                self._services.actions.end_process(process)
            except AppError as err:
                failures.append(str(err))
        if failures:
            raise AppError("\n".join(failures))

    def _release_selected(self) -> None:
        """Confirm, then close the selected handle (or all of the process's)."""
        process = self.selected_process()
        if process is None:
            return
        hold = self._selected_hold()
        holds = (hold,) if hold is not None else process.handle_holds
        holds = tuple(h for h in holds if h.kind is HoldKind.HANDLE)
        if not holds:
            return
        if len(holds) == 1:
            subject = f"handle {holds[0].handle_text} on {holds[0].path}"
        else:
            subject = f"{len(holds)} handles"
        confirmed = self._services.prompts.confirm(
            self,
            "Close handle",
            f"Close {subject} in {ReportFormatter.process_title(process)}?"
            f"\n\n{CLOSE_HANDLE_HELP}",
            "Close handle" if len(holds) == 1 else "Close handles",
        )
        if confirmed:
            self._run_action(partial(self._release_holds, process, holds))

    def _release_holds(self, process: HoldingProcess, holds: Sequence[Hold]) -> None:
        """Release each hold in turn; the first failure stops the rest."""
        for hold in holds:
            self._services.actions.release(process, hold)

    def _run_action(self, action: Callable[[], object]) -> None:
        """Run an action, report failure, and rescan either way."""
        try:
            action()
        except AppError as err:
            self._services.prompts.error(self, "Action failed", str(err))
        self.refresh()

    def _restart_elevated(self) -> None:
        """Relaunch as administrator with the same targets, then close."""
        relaunch = self._services.relaunch_elevated
        if relaunch is None:
            return
        try:
            relaunch(self.targets)
        except AppError as err:
            self.statusBar().showMessage(str(err), 10_000)
            return
        self.close()

    # Context menu and clipboard

    def _show_context_menu(self, position: QPoint) -> None:
        """Offer the actions that fit the clicked row and cell."""
        item = self._tree.itemAt(position)
        if item is None:
            return
        if not item.isSelected():
            self._tree.setCurrentItem(item)
        menu = self.context_menu(self._tree.columnAt(position.x()))
        menu.exec(self._tree.viewport().mapToGlobal(position))

    def context_menu(self, column: int | None = None) -> QMenu:
        """Build the context menu for the selection and the clicked column."""
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        process = self.selected_process()
        hold = self._selected_hold()
        count = len(self.selected_processes())
        end_label = "End process" if count <= 1 else f"End {count} processes"
        menu.addAction(end_label, self._end_selected)
        self._add_release_action(menu, process, hold)
        if process is not None:
            details = menu.addAction("Process details…", self._show_details)
            details.setShortcut(QKeySequence("Alt+Return"))
            details.setToolTip(
                "Command line, working folder, parent, start time, and resource use"
            )
        menu.addSeparator()
        target = hold.path if hold else (process.identity.exe if process else None)
        location = menu.addAction("Open file location", self._open_location)
        location.setEnabled(bool(target))
        menu.addSeparator()
        self._add_copy_actions(menu, column)
        menu.addSeparator()
        menu.addAction("Expand all", self._expand_all)
        menu.addAction("Collapse all", self._collapse_all)
        return menu

    def _add_release_action(
        self, menu: QMenu, process: HoldingProcess | None, hold: Hold | None
    ) -> None:
        """Close handle, or why it is not possible for the selection."""
        label = (
            "Close this handle (advanced)…" if hold else "Close its handles (advanced)…"
        )
        tip = CLOSE_HANDLE_HELP
        enabled = True
        if hold is not None and hold.kind is not HoldKind.HANDLE:
            label, tip = NO_HANDLE_REASONS[hold.kind]
            enabled = False
        elif hold is None and (process is None or not process.handle_holds):
            label, tip = NO_HANDLES_REASON
            enabled = False
        release = menu.addAction(label, self._release_selected)
        release.setToolTip(tip)
        release.setStatusTip(tip)
        release.setEnabled(enabled)

    def _show_details(self) -> None:
        """Show everything known about the selected process."""
        process = self.selected_process()
        if process is None:
            return
        self._services.prompts.details(
            self,
            f"{process.name} (PID {process.pid}) - Details",
            ReportFormatter.process_rows(process),
        )

    def _add_copy_actions(self, menu: QMenu, column: int | None) -> None:
        """Copy one value, the selected rows, or a process with all its holds."""
        item = self._current_item()
        if item is not None and column is not None and 0 <= column < len(COLUMNS):
            names = HOLD_CELLS if item.data(0, HOLD_ROLE) is not None else PROCESS_CELLS
            value = item.text(column)
            if value and names[column]:
                menu.addAction("Copy cell", partial(self._copy_text, value))
        hold = self._selected_hold()
        process = self.selected_process()
        if process is not None:
            details = (
                ReportFormatter.hold_details(process, hold)
                if hold is not None
                else ReportFormatter.process_details(process)
            )
            menu.addAction("Copy details", partial(self._copy_text, details))
        rows = len(self._tree.selectedItems())
        menu.addAction(
            "Copy row" if rows <= 1 else f"Copy {rows} rows", self._copy_selection
        )
        if process is not None:
            menu.addAction(
                f"Copy {process.name} with all {len(process.holds)} holds",
                partial(self._copy_process, process),
            )

    def _open_location(self) -> None:
        """Open the folder that contains the selected path."""
        hold = self._selected_hold()
        process = self.selected_process()
        path = hold.path if hold else (process.identity.exe if process else None)
        if path is None or path == "":
            return
        folder = path if QFileInfo(path).isDir() else path.rsplit("\\", 1)[0]
        self._services.open_url(QUrl.fromLocalFile(folder))

    def _copy_selection(self) -> None:
        """Copy the selected rows as tab-separated text, or the whole report."""
        if self._report is None:
            return
        items = [item for item in self._tree.selectedItems() if not item.isHidden()]
        if not items:
            self._copy_text(ReportFormatter.text(self._report))
            return
        lines = [
            "\t".join(text for c in range(len(COLUMNS)) if (text := item.text(c)))
            for item in items
        ]
        self._copy_text("\n".join(lines) + "\n")

    def _copy_process(self, process: HoldingProcess) -> None:
        """Copy a process and every one of its holds."""
        lines = [ReportFormatter.process_title(process)]
        lines += [
            f"  {h.kind.label}  {h.path}"
            + (f"  ({facts})" if (facts := ReportFormatter.hold_facts(h)) else "")
            for h in process.holds
        ]
        self._copy_text("\n".join(lines) + "\n")

    def _copy_text(self, text: str) -> None:
        """Put ``text`` on the clipboard and confirm it."""
        QGuiApplication.clipboard().setText(text)
        self.statusBar().showMessage("Copied to the clipboard", 3_000)

    def _focus_filter(self) -> None:
        """Move focus to the filter box."""
        self._filter.setFocus()
        self._filter.selectAll()

    def _clear_filter_or_close(self) -> None:
        """Escape clears the filter first, then closes the window."""
        if self._filter.text():
            self._filter.clear()
            return
        self.close()

    # Drag and drop

    @staticmethod
    def _dropped_paths(event: QDragEnterEvent | QDropEvent) -> list[str]:
        """Local paths carried by a drag."""
        return [
            url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()
        ]

    @override
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept dragged files and folders, and show what a drop will add."""
        paths = self._dropped_paths(event)
        if paths:
            event.acceptProposedAction()
            self._overlay.show_for(paths, self._palette)

    @override
    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        """Hide the drop overlay when the drag leaves."""
        self._overlay.hide()
        super().dragLeaveEvent(event)

    @override
    def dropEvent(self, event: QDropEvent) -> None:
        """Add dropped files and folders."""
        self._overlay.hide()
        paths = self._dropped_paths(event)
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)
