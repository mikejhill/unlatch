"""The target card: what is being checked, with ways to add and remove items."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import override

from PySide6.QtCore import QFileInfo, QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QLabel,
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


class ChipStrip(QWidget):
    """One line of item chips; whatever does not fit goes in a +N more menu.

    The overflow button always sits at the end of the line, never on a line
    of its own, and lists every hidden item with a remove action.
    """

    removed = Signal(int)  # index into the items

    SPACING = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chips")
        self._chips: list[QWidget] = []
        self._names: list[str] = []
        self._palette: Palette | None = None
        self.more = QToolButton(self)
        self.more.setObjectName("chipMore")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # Put the chevron after the text, inside the button
        self.more.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.more.setMenu(QMenu(self.more))
        self.more.hide()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @property
    def visible_names(self) -> list[str]:
        """Names of the chips shown on the line."""
        return [
            n for n, c in zip(self._names, self._chips, strict=True) if c.isVisible()
        ]

    @property
    def overflow_names(self) -> list[str]:
        """Names of the items only reachable through +N more."""
        return [
            n
            for n, c in zip(self._names, self._chips, strict=True)
            if not c.isVisible()
        ]

    def set_items(
        self, names: list[str], tooltips: list[str], palette: Palette
    ) -> None:
        """Show one chip per item."""
        for chip in self._chips:
            chip.deleteLater()
        self._palette = palette
        self._names = list(names)
        self._chips = [
            self._chip(index, name, tip)
            for index, (name, tip) in enumerate(zip(names, tooltips, strict=True))
        ]
        self.more.setIcon(Icons.icon(Glyph.CHEVRON, palette.text, 12))
        self._arrange()

    @override
    def sizeHint(self) -> QSize:
        """One chip high."""
        height = max(
            [chip.sizeHint().height() for chip in self._chips]
            + [self.more.sizeHint().height()]
        )
        return QSize(super().sizeHint().width(), height)

    @override
    def resizeEvent(self, event: QResizeEvent) -> None:
        """Re-fit the line to the new width."""
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        """Place as many chips as fit, then +N more for the rest."""
        width = self.width()
        x = 0
        shown = 0
        for index, chip in enumerate(self._chips):
            chip_width = chip.sizeHint().width()
            after = len(self._chips) - index - 1
            reserve = self._more_width(after) + self.SPACING if after else 0
            if x + chip_width + reserve > width and index > 0:
                break
            x += chip_width + self.SPACING
            shown += 1
        x = 0
        height = self.sizeHint().height()
        for index, chip in enumerate(self._chips):
            visible = index < shown
            chip.setVisible(visible)
            if visible:
                hint = chip.sizeHint()
                chip.setGeometry(
                    x, (height - hint.height()) // 2, hint.width(), hint.height()
                )
                x += hint.width() + self.SPACING
        hidden = list(range(shown, len(self._chips)))
        self._fill_more(hidden)
        if hidden:
            hint = self.more.sizeHint()
            self.more.setGeometry(
                x, (height - hint.height()) // 2, hint.width(), hint.height()
            )
        self.more.setVisible(bool(hidden))

    def _more_width(self, count: int) -> int:
        """Width of the overflow button showing ``count``."""
        self.more.setText(f"+{count} more")
        return self.more.sizeHint().width()

    def _fill_more(self, hidden: list[int]) -> None:
        """List each hidden item in the overflow menu."""
        self.more.setText(f"+{len(hidden)} more")
        menu = self.more.menu()
        menu.clear()
        for index in hidden:
            menu.addAction(f"Remove {self._names[index]}", self._remover(index))

    def _chip(self, index: int, name: str, tooltip: str) -> QFrame:
        """A pill with the item's name and a remove button."""
        chip = QFrame(self)
        chip.setObjectName("chip")
        chip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, on=True)
        chip.setToolTip(tooltip)
        row = QHBoxLayout(chip)
        row.setContentsMargins(10, 2, 2, 2)
        row.setSpacing(2)
        row.addWidget(QLabel(name, chip))
        remove = QToolButton(chip)
        remove.setObjectName("chipRemove")
        remove.setAccessibleName(f"Remove {name}")
        remove.setToolTip(f"Stop checking {name}")
        if self._palette is not None:
            remove.setIcon(Icons.icon(Glyph.CLOSE, self._palette.muted, 12))
        remove.clicked.connect(self._remover(index))
        row.addWidget(remove)
        chip.show()
        return chip

    def _remover(self, index: int) -> Callable[[], None]:
        """A slot that asks to remove the item at ``index``."""
        return lambda: self.removed.emit(index)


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
        self.chips = ChipStrip(self)
        self.chips.removed.connect(self.remove_requested.emit)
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
        several = len(specs) > 1
        self.chips.setVisible(several)
        if several:
            self.chips.set_items(names, [spec.target.path for spec in specs], palette)
