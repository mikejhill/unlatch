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
    QDropEvent,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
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
from unlatch.core.matching import TargetSpec, WindowsPath
from unlatch.exceptions import AppError
from unlatch.gui.icons import Glyph, Icons
from unlatch.gui.prompts import DialogPrompts, Prompts
from unlatch.gui.scanner import ScanController, ScanFunction
from unlatch.gui.theme import Theme
from unlatch.gui.widgets import Card, GlyphLabel, StatePage, SummaryCard
from unlatch.models import Hold, HoldingProcess, HoldKind, ScanReport
from unlatch.output import ReportFormatter

logger = logging.getLogger(__name__)

PROCESS_ROLE = Qt.ItemDataRole.UserRole
HOLD_ROLE = Qt.ItemDataRole.UserRole + 1
COLUMNS = ("Process", "PID", "User", "Holds")
NAMES_SHOWN = 3  # target names listed before "and N more"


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
        layout.setContentsMargins(20, 16, 20, 8)
        layout.setSpacing(12)
        self._target_card = self._build_target_card()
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
        self._build_actions()
        self.statusBar().setSizeGripEnabled(True)

    def _build_target_card(self) -> Card:
        """What is being checked, with the ways to change it."""
        card = Card(self)
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(12)
        self._target_icon = QLabel(card)
        self._target_icon.setFixedSize(32, 32)
        row.addWidget(self._target_icon)
        text = QVBoxLayout()
        text.setSpacing(0)
        self._target_name = QLabel(card)
        self._target_name.setObjectName("targetName")
        self._target_path = QLabel(card)
        self._target_path.setObjectName("targetPath")
        self._target_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        text.addWidget(self._target_name)
        text.addWidget(self._target_path)
        row.addLayout(text, 1)
        self._add_button = QToolButton(card)
        self._add_button.setText("Add")
        self._add_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add_menu = QMenu(self._add_button)
        add_menu.addAction("Add &files…", self._choose_files)
        add_menu.addAction("Add f&older…", self._choose_folder)
        self._add_button.setMenu(add_menu)
        row.addWidget(self._add_button)
        self._remove_button = QPushButton("Clear", card)
        self._remove_button.setObjectName("removeTargets")
        self._remove_button.setToolTip("Stop checking these items")
        self._remove_button.clicked.connect(self._clear_targets)
        row.addWidget(self._remove_button)
        return card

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
        self._end_button = QPushButton("&End process", bar)
        self._end_button.setObjectName("danger")
        self._end_button.setToolTip("End the selected process (Delete)")
        self._end_button.setEnabled(False)
        self._end_button.clicked.connect(self._end_selected)
        row.addWidget(self._end_button)
        return bar

    def _build_empty_page(self) -> StatePage:
        """The first thing a user sees with nothing to check."""
        page = StatePage(
            Glyph.DROP,
            "Drop files or folders here",
            "Unlatch shows which processes hold them and lets you free them.",
        )
        files = QPushButton("Add files…", page)
        files.setObjectName("primary")
        files.clicked.connect(self._choose_files)
        folder = QPushButton("Add folder…", page)
        folder.clicked.connect(self._choose_folder)
        page.add_button(files)
        page.add_button(folder)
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
        tree = QTreeWidget(self)
        tree.setObjectName("results")
        tree.setColumnCount(len(COLUMNS))
        tree.setHeaderLabels(list(COLUMNS))
        tree.setUniformRowHeights(True)
        tree.setIndentation(18)
        tree.setIconSize(QSize(20, 20))
        tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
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
            (QKeySequence.StandardKey.Open, self._choose_files),
            (QKeySequence.StandardKey.Copy, self._copy_selection),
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
        self._add_button.setIcon(Icons.icon(Glyph.ADD, palette.text))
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
            [identity.name, str(identity.pid), identity.user or "", summary]
        )
        item.setData(0, PROCESS_ROLE, process)
        font = QFont(item.font(0))
        font.setBold(True)
        item.setFont(0, font)
        item.setIcon(0, self._process_icon(identity.exe))
        item.setToolTip(0, identity.exe or identity.name)
        for hold in process.holds:
            child = QTreeWidgetItem([hold.kind.label, "", "", hold.path])
            child.setData(0, PROCESS_ROLE, process)
            child.setData(0, HOLD_ROLE, hold)
            child.setForeground(0, self._muted_brush())
            child.setToolTip(3, hold.path)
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
        """Counts and timing, then what could not be checked."""
        processes = len(report.processes)
        parts = []
        if processes:
            parts.append(f"{processes} process{'es' if processes != 1 else ''}")
            parts.append(
                f"{report.hold_count} hold{'s' if report.hold_count != 1 else ''}"
            )
        parts.append(f"checked in {report.duration:.2f} s")
        if ReportFormatter.visibility_note(report) is not None:
            parts.append(f"{report.inaccessible} hidden")
        parts.extend(report.warnings)
        return " · ".join(parts)

    # Selection and filtering

    def selected_process(self) -> HoldingProcess | None:
        """The process for the selected row, if any."""
        items = self._tree.selectedItems()
        if not items:
            return None
        process = items[0].data(0, PROCESS_ROLE)
        return process if isinstance(process, HoldingProcess) else None

    def _selected_hold(self) -> Hold | None:
        """The hold for the selected child row, if any."""
        items = self._tree.selectedItems()
        if not items:
            return None
        hold = items[0].data(0, HOLD_ROLE)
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
        needle = text.strip().casefold()
        for index in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(index)
            if item is None:
                continue
            children = (item.child(row) for row in range(item.childCount()))
            haystack = " ".join(
                [item.text(column) for column in range(len(COLUMNS))]
                + [child.text(3) for child in children if child is not None]
            ).casefold()
            item.setHidden(bool(needle) and needle not in haystack)

    def _update_buttons(self) -> None:
        """Enable End process only when a process is selected."""
        self._end_button.setEnabled(self.selected_process() is not None)

    # Targets

    def _refresh_targets(self) -> None:
        """Show the targets in the target card and the title."""
        self._update_title()
        if not self._specs:
            return
        self._target_card.setVisible(True)
        first = self._specs[0].target
        ratio = self.devicePixelRatioF() or 1.0
        if len(self._specs) > 1:
            pixmap = Icons.pixmap(Glyph.FILES, self._palette.muted, 32, ratio)
        else:
            icon = (
                self._icons.icon(QFileIconProvider.IconType.Folder)
                if first.is_dir
                else self._icons.icon(QFileInfo(first.path))
            )
            pixmap = icon.pixmap(QSize(32, 32), ratio)
        self._target_icon.setPixmap(pixmap)
        names = [self._leaf(spec.target.path) for spec in self._specs]
        if len(self._specs) == 1:
            self._target_name.setText(names[0])
            parent = first.path[: len(first.path) - len(names[0])].rstrip("\\")
            self._target_path.setText(parent if names[0] != first.path else "Drive")
        else:
            self._target_name.setText(f"{len(self._specs)} items")
            shown = ", ".join(names[:NAMES_SHOWN])
            hidden = len(names) - NAMES_SHOWN
            more = f", and {hidden} more" if hidden > 0 else ""
            self._target_path.setText(shown + more)
        self._target_path.setToolTip("\n".join(self.targets))

    @staticmethod
    def _leaf(path: str) -> str:
        """The last component of a path (the whole path for a drive root)."""
        return ReportFormatter.leaf_name(path)

    def _update_title(self) -> None:
        """Window title names the target."""
        if not self._specs:
            self.setWindowTitle(APP_NAME)
            return
        name = self._leaf(self._specs[0].target.path)
        more = f" and {len(self._specs) - 1} more" if len(self._specs) > 1 else ""
        self.setWindowTitle(f"{name}{more} - {APP_NAME}")

    def _choose_files(self) -> None:
        """Pick files to add."""
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files")
        if paths:
            self.add_paths(paths)

    def _choose_folder(self) -> None:
        """Pick a folder to add."""
        path = QFileDialog.getExistingDirectory(self, "Add folder")
        if path:
            self.add_paths([path])

    def _clear_targets(self) -> None:
        """Stop checking every target."""
        self._specs.clear()
        self._refresh_targets()
        self.refresh()

    # Actions

    def _end_selected(self) -> None:
        """Confirm, then end the selected process."""
        process = self.selected_process()
        if process is None:
            return
        confirmed = self._services.prompts.confirm(
            self,
            "End process",
            f"End {ReportFormatter.process_title(process)}?\n\n"
            "Any unsaved work in it will be lost.",
            "End process",
        )
        if confirmed:
            self._run_action(partial(self._services.actions.end_process, process))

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
        noun = "this handle" if len(holds) == 1 else f"{len(holds)} handles"
        confirmed = self._services.prompts.confirm(
            self,
            "Release handle",
            f"Close {noun} in {ReportFormatter.process_title(process)}?\n\n"
            "The program is not told; it may lose data, misbehave, or crash. "
            "Ending the process is safer.",
            "Release",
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
        """Offer the actions that fit the clicked row."""
        item = self._tree.itemAt(position)
        if item is None:
            return
        self._tree.setCurrentItem(item)
        menu = self.context_menu()
        menu.exec(self._tree.viewport().mapToGlobal(position))

    def context_menu(self) -> QMenu:
        """Build the context menu for the current selection."""
        menu = QMenu(self)
        process = self.selected_process()
        hold = self._selected_hold()
        menu.addAction("End process", self._end_selected)
        release = menu.addAction(
            "Release this handle" if hold else "Release its handles",
            self._release_selected,
        )
        handles = (hold,) if hold else (process.handle_holds if process else ())
        release.setEnabled(any(h.kind is HoldKind.HANDLE for h in handles))
        menu.addSeparator()
        target = hold.path if hold else (process.identity.exe if process else None)
        location = menu.addAction("Open file location", self._open_location)
        location.setEnabled(bool(target))
        menu.addAction("Copy details", self._copy_selection)
        return menu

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
        """Copy the selected process, or the whole report, as text."""
        if self._report is None:
            return
        process = self.selected_process()
        if process is None:
            text = ReportFormatter.text(self._report)
        else:
            lines = [ReportFormatter.process_title(process)]
            lines += [f"  {h.kind.label}  {h.path}" for h in process.holds]
            text = "\n".join(lines) + "\n"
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

    @override
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept dragged files and folders."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    @override
    def dropEvent(self, event: QDropEvent) -> None:
        """Add dropped files and folders."""
        paths = [
            url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()
        ]
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)
