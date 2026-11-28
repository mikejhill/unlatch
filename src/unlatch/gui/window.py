"""The main window: targets, scan results, and actions."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Protocol, override

from PySide6.QtCore import QFileInfo, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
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
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from unlatch import APP_NAME
from unlatch.core.matching import TargetSpec, WindowsPath
from unlatch.exceptions import AppError
from unlatch.gui.prompts import DialogPrompts, Prompts
from unlatch.gui.scanner import ScanController, ScanFunction
from unlatch.models import Hold, HoldingProcess, HoldKind, ScanReport
from unlatch.output import ReportFormatter

logger = logging.getLogger(__name__)

PROCESS_ROLE = Qt.ItemDataRole.UserRole
HOLD_ROLE = Qt.ItemDataRole.UserRole + 1


class Actions(Protocol):
    """The verified actions the window can take."""

    def end_process(self, process: HoldingProcess) -> None:
        """End a process."""
        ...

    def release(self, process: HoldingProcess, hold: Hold) -> None:
        """Close one handle."""
        ...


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
        self._icons = QFileIconProvider()
        self._scanner = ScanController(services.scan, self)
        self._scanner.started.connect(self._on_scan_started)
        self._scanner.finished.connect(self._show_report)
        self._scanner.failed.connect(self._show_error)
        self.setAcceptDrops(True)
        self.resize(860, 560)
        self._build()
        self._update_title()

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
        """The one-sentence summary above the results."""
        return self._headline.text()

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
            self._headline.clear()
            self._pages.setCurrentIndex(Page.EMPTY)
            self.statusBar().showMessage(self._take_notice())
            return
        self._scanner.request(self._specs)

    # Layout

    def _build(self) -> None:
        """Create the widgets."""
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 12, 16, 8)
        layout.setSpacing(10)
        layout.addWidget(self._build_banner())
        layout.addLayout(self._build_targets())
        layout.addLayout(self._build_toolbar())
        self._headline = QLabel(self)
        self._headline.setObjectName("headline")
        self._headline.setWordWrap(True)
        self._headline.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self._headline)
        self._pages = QStackedWidget(self)
        self._pages.addWidget(self._build_message_page(
            "Drop files or folders here", "Or choose Add files or Add folder."
        ))  # fmt: skip
        self._pages.addWidget(self._build_scanning_page())
        self._pages.addWidget(self._build_message_page(
            "Nothing is holding this", "You can rename, move, or delete it now.",
            QStyle.StandardPixmap.SP_DialogApplyButton,
        ))  # fmt: skip
        self._pages.addWidget(self._build_tree())
        self._error_page = self._build_message_page(
            "The scan failed", "", QStyle.StandardPixmap.SP_MessageBoxCritical
        )
        self._pages.addWidget(self._error_page)
        layout.addWidget(self._pages, 1)
        self.setCentralWidget(central)
        self._build_actions()
        self.statusBar().setSizeGripEnabled(True)

    def _build_banner(self) -> QFrame:
        """Elevation notice, shown only when not running as administrator."""
        banner = QFrame(self)
        banner.setObjectName("elevationBanner")
        banner.setFrameShape(QFrame.Shape.StyledPanel)
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 6, 10, 6)
        text = QLabel(
            "Processes started by other users or as administrator are hidden. "
            "Restart as administrator to see them.",
            banner,
        )
        text.setWordWrap(True)
        row.addWidget(text, 1)
        self._elevate_button = QPushButton("Restart as administrator", banner)
        self._elevate_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_VistaShield)
        )
        self._elevate_button.clicked.connect(self._restart_elevated)
        self._elevate_button.setEnabled(self._services.relaunch_elevated is not None)
        row.addWidget(self._elevate_button)
        banner.setVisible(not self._services.elevated)
        self._banner = banner
        return banner

    def _build_targets(self) -> QHBoxLayout:
        """The list of targets and the buttons that add more."""
        row = QHBoxLayout()
        self._target_list = QListWidget(self)
        self._target_list.setObjectName("targets")
        self._target_list.setMaximumHeight(72)
        self._target_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self._target_list.setAccessibleName("Files and folders being checked")
        row.addWidget(self._target_list, 1)
        buttons = QVBoxLayout()
        add_files = QPushButton("Add &files…", self)
        add_files.clicked.connect(self._choose_files)
        add_folder = QPushButton("Add f&older…", self)
        add_folder.clicked.connect(self._choose_folder)
        self._remove_button = QPushButton("Remo&ve", self)
        self._remove_button.setObjectName("removeTargets")
        self._remove_button.clicked.connect(self._remove_selected_targets)
        for button in (add_files, add_folder, self._remove_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        row.addLayout(buttons)
        return row

    def _build_toolbar(self) -> QHBoxLayout:
        """Filter, refresh, and end buttons."""
        row = QHBoxLayout()
        self._filter = QLineEdit(self)
        self._filter.setPlaceholderText("Filter by process, user, or path (Ctrl+F)")
        self._filter.setClearButtonEnabled(True)
        self._filter.textChanged.connect(self._apply_filter)
        row.addWidget(self._filter, 1)
        self._refresh_button = QPushButton("&Refresh", self)
        self._refresh_button.setToolTip("Scan again (F5)")
        self._refresh_button.clicked.connect(self.refresh)
        row.addWidget(self._refresh_button)
        self._end_button = QPushButton("&End process", self)
        self._end_button.setToolTip("End the selected process (Delete)")
        self._end_button.setEnabled(False)
        self._end_button.clicked.connect(self._end_selected)
        row.addWidget(self._end_button)
        return row

    def _build_scanning_page(self) -> QWidget:
        """Busy indicator shown while a scan runs."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        label = QLabel("Looking for processes…", page)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        bar = QProgressBar(page)
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setMaximumWidth(320)
        layout.addWidget(bar, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(2)
        return page

    def _build_message_page(
        self,
        title: str,
        detail: str,
        icon: QStyle.StandardPixmap | None = None,
    ) -> QWidget:
        """A centered icon, title, and explanation."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        if icon is not None:
            picture = QLabel(page)
            picture.setPixmap(self.style().standardIcon(icon).pixmap(48, 48))
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(picture)
        heading = QLabel(title, page)
        heading.setObjectName("pageTitle")
        font = QFont(heading.font())
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        heading.setFont(font)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        body = QLabel(detail, page)
        body.setObjectName("pageDetail")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(body)
        layout.addStretch(2)
        return page

    def _build_tree(self) -> QTreeWidget:
        """Results: one row per process, one child row per hold."""
        tree = QTreeWidget(self)
        tree.setObjectName("results")
        tree.setColumnCount(4)
        tree.setHeaderLabels(["Process", "PID", "User", "What it holds"])
        tree.setAlternatingRowColors(True)
        tree.setUniformRowHeights(True)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(self._show_context_menu)
        tree.itemSelectionChanged.connect(self._update_buttons)
        tree.setAccessibleName("Processes holding the files")
        header = tree.header()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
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

    # Scan results

    def _on_scan_started(self) -> None:
        """Show progress unless results are already on screen."""
        self._refresh_button.setEnabled(False)
        if self._pages.currentIndex() != Page.RESULTS:
            self._pages.setCurrentIndex(Page.SCANNING)
        self.statusBar().showMessage("Scanning…")

    def _show_report(self, report: ScanReport) -> None:
        """Populate the tree, or the free page, from a report."""
        self._report = report
        self._refresh_button.setEnabled(True)
        selected = self._selected_pid()
        self._tree.clear()
        for process in report.processes:
            self._tree.addTopLevelItem(self._process_item(process))
        self._tree.expandAll()
        self._restore_selection(selected)
        self._apply_filter(self._filter.text())
        self._pages.setCurrentIndex(Page.FREE if report.is_free else Page.RESULTS)
        self._headline.setText(ReportFormatter.headline(report))
        notice = self._take_notice()
        status = self._status_text(report)
        self.statusBar().showMessage(f"{status} · {notice}" if notice else status)
        self._update_buttons()
        self.report_shown.emit(report)

    def _show_error(self, message: str) -> None:
        """Show the error page."""
        self._refresh_button.setEnabled(True)
        detail = self._error_page.findChild(QLabel, "pageDetail")
        if isinstance(detail, QLabel):
            detail.setText(message)
        self._pages.setCurrentIndex(Page.ERROR)
        self._headline.clear()
        self.statusBar().showMessage("Scan failed")

    def _take_notice(self) -> str:
        """Return and clear the pending notice about rejected paths."""
        notice, self._notice = self._notice, ""
        return notice

    def _process_item(self, process: HoldingProcess) -> QTreeWidgetItem:
        """Build a process row with one child per hold."""
        identity = process.identity
        count = len(process.holds)
        summary = process.holds[0].path if count == 1 else f"{count} items"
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
            child.setToolTip(3, hold.path)
            item.addChild(child)
        return item

    def _process_icon(self, exe: str | None) -> QIcon:
        """The program's own icon, or a generic one."""
        if exe is not None:
            icon = self._icons.icon(QFileInfo(exe))
            if not icon.isNull():
                return icon
        return self._icons.icon(QFileIconProvider.IconType.File)

    @staticmethod
    def _status_text(report: ScanReport) -> str:
        """Counts, timing, and visibility for the status bar."""
        processes = len(report.processes)
        parts = [
            f"{processes} process{'es' if processes != 1 else ''}",
            f"{report.hold_count} hold{'s' if report.hold_count != 1 else ''}",
            f"scanned in {report.duration:.2f} s",
        ]
        note = ReportFormatter.visibility_note(report)
        if note is not None:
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
                [item.text(column) for column in range(4)]
                + [child.text(3) for child in children if child is not None]
            ).casefold()
            item.setHidden(bool(needle) and needle not in haystack)

    def _update_buttons(self) -> None:
        """Enable End process only when a process is selected."""
        self._end_button.setEnabled(self.selected_process() is not None)
        self._remove_button.setEnabled(bool(self._specs))

    # Targets

    def _refresh_targets(self) -> None:
        """Show the targets in the list and the title."""
        self._target_list.clear()
        for spec in self._specs:
            kind = QFileIconProvider.IconType.Folder if spec.target.is_dir else None
            icon = (
                self._icons.icon(kind)
                if kind is not None
                else self._icons.icon(QFileInfo(spec.target.path))
            )
            QListWidgetItem(icon, spec.target.path, self._target_list)
        self._update_title()
        self._update_buttons()

    def _update_title(self) -> None:
        """Window title names the target."""
        if not self._specs:
            self.setWindowTitle(APP_NAME)
            return
        first = self._specs[0].target.path
        name = first.rstrip("\\").rsplit("\\", 1)[-1] or first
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

    def _remove_selected_targets(self) -> None:
        """Drop the selected targets (all of them when none is selected)."""
        rows = sorted(
            {index.row() for index in self._target_list.selectedIndexes()},
            reverse=True,
        ) or list(range(len(self._specs) - 1, -1, -1))
        for row in rows:
            del self._specs[row]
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
