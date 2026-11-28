"""The results tree: processes with their holds, and how selection reads."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)


class ResultsTree(QTreeWidget):
    """A tree whose arrow keys move between processes and holds in one press.

    With whole-row selection, Qt's Left and Right first walk across columns.
    Here Left collapses a process or moves from a hold to its process, and
    Right expands a process or moves to its first hold, from any column.

    When holds are selected, their process row gets a light group highlight,
    so it is clear which process an action such as End process applies to.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._group_color = QColor(0, 0, 0, 0)
        self._grouped: list[QTreeWidgetItem] = []
        self.itemSelectionChanged.connect(self.update_group_highlight)

    def set_group_color(self, color: str) -> None:
        """The background for a process whose holds are selected."""
        self._group_color = QColor(color)
        self.update_group_highlight()

    def grouped_items(self) -> list[QTreeWidgetItem]:
        """Process rows currently shown with the group highlight."""
        return list(self._grouped)

    def update_group_highlight(self) -> None:
        """Highlight each unselected process that has a selected hold."""
        grouped: list[QTreeWidgetItem] = []
        for item in self.selectedItems():
            parent = item.parent()
            if parent is not None and not parent.isSelected() and parent not in grouped:
                grouped.append(parent)
        self._grouped = grouped
        self.viewport().update()

    @override
    def drawRow(
        self,
        painter: QPainter,
        options: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
        /,
    ) -> None:
        """Paint the group highlight under a process row, across its full width."""
        row = QPersistentModelIndex(index)
        grouped = (
            QPersistentModelIndex(self.indexFromItem(item)) for item in self._grouped
        )
        if any(row == other for other in grouped):
            painter.fillRect(options.rect, self._group_color)
        super().drawRow(painter, options, index)

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Move between processes and holds with Left and Right."""
        item = self.currentItem()
        key = event.key()
        if item is None or event.modifiers() not in (
            Qt.KeyboardModifier.NoModifier,
            Qt.KeyboardModifier.KeypadModifier,
        ):
            super().keyPressEvent(event)
            return
        if key == Qt.Key.Key_Left and self._left(item):
            return
        if key == Qt.Key.Key_Right and self._right(item):
            return
        super().keyPressEvent(event)

    def _left(self, item: QTreeWidgetItem) -> bool:
        """Collapse an open process, or go from a hold to its process."""
        if item.childCount() and item.isExpanded():
            item.setExpanded(False)
            self.setCurrentItem(item, 0)
            return True
        parent = item.parent()
        if parent is not None:
            self.setCurrentItem(parent, 0)
            return True
        return False

    def _right(self, item: QTreeWidgetItem) -> bool:
        """Expand a closed process, or go from an open process to its first hold."""
        if not item.childCount():
            return False
        if not item.isExpanded():
            item.setExpanded(True)
            self.setCurrentItem(item, 0)
            return True
        first = item.child(0)
        if first is not None:
            self.setCurrentItem(first, 0)
            return True
        return False
