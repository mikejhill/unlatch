"""Dialogs that ask or tell the user something, replaceable in tests."""

from __future__ import annotations

from typing import Protocol

from PySide6.QtWidgets import QMessageBox, QWidget


class Prompts(Protocol):
    """Questions and notices shown by the main window."""

    def confirm(self, parent: QWidget, title: str, text: str, action: str) -> bool:
        """Ask before a destructive action; True means go ahead."""
        ...

    def error(self, parent: QWidget, title: str, text: str) -> None:
        """Tell the user an action failed."""
        ...


class DialogPrompts:
    """Prompts shown as standard message boxes."""

    def confirm(self, parent: QWidget, title: str, text: str, action: str) -> bool:
        """Ask with a warning box whose default button is Cancel."""
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=parent)
        go = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is go

    def error(self, parent: QWidget, title: str, text: str) -> None:
        """Show an error box."""
        QMessageBox.critical(parent, title, text)
