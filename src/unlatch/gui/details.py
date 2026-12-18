"""A dialog that lists everything known about one process."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtGui import QGuiApplication, QTextOption
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

MULTILINE_LABELS = frozenset({"Command Line"})
COMMAND_LINE_ROWS = 4


class DetailsDialog(QDialog):
    """Read-only, selectable facts with Copy and Close buttons."""

    def __init__(
        self, title: str, rows: Sequence[tuple[str, str]], parent: QWidget | None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self._rows = tuple(rows)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        for label, value in self._rows:
            form.addRow(f"{label}:", self._value_widget(label, value))
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        copy = QPushButton("Copy", buttons)
        buttons.addButton(copy, QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(self.copy)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def text(self) -> str:
        """The facts as ``Label: value`` lines."""
        return "\n".join(f"{label}: {value}" for label, value in self._rows)

    def copy(self) -> None:
        """Put every fact on the clipboard."""
        QGuiApplication.clipboard().setText(self.text)

    def _value_widget(self, label: str, value: str) -> QWidget:
        """A selectable field; long command lines wrap anywhere."""
        if label in MULTILINE_LABELS:
            box = QPlainTextEdit(value, self)
            box.setReadOnly(True)
            box.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
            line = box.fontMetrics().lineSpacing()
            box.setFixedHeight(line * COMMAND_LINE_ROWS + 12)
            box.setAccessibleName(label)
            return box
        field = QLineEdit(value, self)
        field.setReadOnly(True)
        field.setCursorPosition(0)
        field.setAccessibleName(label)
        field.setToolTip(value)
        return field
