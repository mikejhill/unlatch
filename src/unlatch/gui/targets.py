"""The target card: what is being checked, with ways to add and remove items."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import override

from PySide6.QtCore import QFileInfo, QMargins, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from unlatch.core.matching import TargetSpec
from unlatch.gui.icons import Glyph, Icons
from unlatch.gui.theme import Palette
from unlatch.gui.widgets import Card, SplitButton
from unlatch.output import ReportFormatter
from unlatch.picking import PickMode

MAX_CHIPS = 8


class FlowLayout(QLayout):
    """Lays widgets out left to right, wrapping to new lines as needed."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    @override
    def addItem(self, item: QLayoutItem) -> None:
        """Append an item."""
        self._items.append(item)

    @override
    def count(self) -> int:
        """Number of items."""
        return len(self._items)

    @override
    def itemAt(self, index: int) -> QLayoutItem | None:
        """The item at ``index``."""
        return self._items[index] if 0 <= index < len(self._items) else None

    @override
    def takeAt(self, index: int) -> QLayoutItem | None:
        """Remove and return the item at ``index``."""
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    @override
    def expandingDirections(self) -> Qt.Orientation:
        """Flow layouts do not expand."""
        return Qt.Orientation(0)

    @override
    def hasHeightForWidth(self) -> bool:
        """The height depends on the width."""
        return True

    @override
    def heightForWidth(self, width: int) -> int:
        """Height needed to lay out every item in ``width``."""
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    @override
    def setGeometry(self, rect: QRect) -> None:
        """Place the items."""
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    @override
    def sizeHint(self) -> QSize:
        """Preferred size."""
        return self.minimumSize()

    @override
    def minimumSize(self) -> QSize:
        """The largest single item."""
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins: QMargins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        """Lay items out in rows; return the total height."""
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() and line > 0:
                x, y, line = rect.x(), y + line + self._spacing, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line = max(line, hint.height())
        return y + line - rect.y()


class TargetCard(Card):
    """Shows the targets; adds, removes, and clears them."""

    add_requested = Signal(object)  # PickMode
    remove_requested = Signal(int)  # index into the targets
    clear_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icons = QFileIconProvider()
        self._specs: tuple[TargetSpec, ...] = ()
        self._palette: Palette | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 10, 10)
        outer.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.icon = QLabel(self)
        self.icon.setFixedSize(32, 32)
        row.addWidget(self.icon)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.name = QLabel(self)
        self.name.setObjectName("targetName")
        self.path = QLabel(self)
        self.path.setObjectName("targetPath")
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self.name)
        text.addWidget(self.path)
        row.addLayout(text, 1)
        menu = QMenu(self)
        menu.addAction("Add &files…", lambda: self.add_requested.emit(PickMode.FILES))
        menu.addAction("Add f&older…", lambda: self.add_requested.emit(PickMode.FOLDER))
        self.add_button = SplitButton("Add…", menu, self)
        self.add_button.main.setToolTip("Add files, or a folder with Add this folder")
        self.add_button.main.clicked.connect(
            lambda: self.add_requested.emit(PickMode.ANY)
        )
        row.addWidget(self.add_button)
        self.clear_button = QPushButton("Clear", self)
        self.clear_button.setObjectName("removeTargets")
        self.clear_button.setToolTip("Stop checking every item")
        self.clear_button.clicked.connect(self.clear_requested.emit)
        row.addWidget(self.clear_button)
        outer.addLayout(row)
        self.chips = QWidget(self)
        self.chips.setObjectName("chips")
        self._flow = FlowLayout(self.chips)
        self.chips.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum
        )
        outer.addWidget(self.chips)

    def set_targets(self, specs: Sequence[TargetSpec], palette: Palette) -> None:
        """Show ``specs``: a summary, and a removable chip per item when several."""
        self._specs = tuple(specs)
        self._palette = palette
        self.setVisible(bool(specs))
        if not specs:
            return
        ratio = self.devicePixelRatioF() or 1.0
        first = specs[0].target
        names = [ReportFormatter.leaf_name(spec.target.path) for spec in specs]
        if len(specs) == 1:
            icon = (
                self._icons.icon(QFileIconProvider.IconType.Folder)
                if first.is_dir
                else self._icons.icon(QFileInfo(first.path))
            )
            self.icon.setPixmap(icon.pixmap(QSize(32, 32), ratio))
            self.name.setText(names[0])
            parent = first.path[: len(first.path) - len(names[0])].rstrip("\\")
            self.path.setText(parent if names[0] != first.path else "Drive")
        else:
            self.icon.setPixmap(Icons.pixmap(Glyph.FILES, palette.muted, 32, ratio))
            self.name.setText(f"{len(specs)} items")
            self.path.setText("Hover an item to see its path")
        self.path.setToolTip("\n".join(spec.target.path for spec in specs))
        self._fill_chips(names)

    def _fill_chips(self, names: list[str]) -> None:
        """One chip per target, the first few shown and the rest in a menu."""
        while (item := self._flow.takeAt(0)) is not None:
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        several = len(names) > 1
        self.chips.setVisible(several)
        if not several:
            return
        for index, name in enumerate(names[:MAX_CHIPS]):
            self._flow.addWidget(self._chip(index, name))
        hidden = list(enumerate(names))[MAX_CHIPS:]
        if hidden:
            more = QToolButton(self.chips)
            more.setObjectName("chipMore")
            more.setText(f"+{len(hidden)} more")
            more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(more)
            for index, name in hidden:
                menu.addAction(f"Remove {name}", self._remover(index))
            more.setMenu(menu)
            self._flow.addWidget(more)

    def _chip(self, index: int, name: str) -> QFrame:
        """A pill with the item's name and a remove button."""
        chip = QFrame(self.chips)
        chip.setObjectName("chip")
        chip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, on=True)
        chip.setToolTip(self._specs[index].target.path)
        row = QHBoxLayout(chip)
        row.setContentsMargins(10, 2, 2, 2)
        row.setSpacing(2)
        label = QLabel(name, chip)
        row.addWidget(label)
        remove = QToolButton(chip)
        remove.setObjectName("chipRemove")
        if self._palette is not None:
            remove.setIcon(Icons.icon(Glyph.CLOSE, self._palette.muted, 12))
        remove.setAccessibleName(f"Remove {name}")
        remove.setToolTip(f"Stop checking {name}")
        remove.clicked.connect(self._remover(index))
        row.addWidget(remove)
        return chip

    def _remover(self, index: int) -> Callable[[], None]:
        """A slot that asks to remove the target at ``index``."""
        return lambda: self.remove_requested.emit(index)
