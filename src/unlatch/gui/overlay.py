"""The drop overlay: shows what a drag will do before the user lets go."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QFileInfo, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from unlatch.gui.icons import Glyph
from unlatch.gui.theme import Palette
from unlatch.gui.widgets import GlyphLabel


class DropOverlay(QWidget):
    """A translucent panel over the window while files are dragged onto it."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("dropOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, on=True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on=True)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        self.icon = GlyphLabel(56, self)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title = QLabel(self)
        self.title.setObjectName("dropTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)
        self.detail = QLabel("Release to check what holds them.", self)
        self.detail.setObjectName("dropDetail")
        self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.detail)
        layout.addStretch(1)
        self.hide()

    @staticmethod
    def describe(paths: Sequence[str]) -> str:
        """Say what a drop adds, such as ``Add 2 files and 1 folder``."""
        folders = sum(1 for path in paths if QFileInfo(path).isDir())
        files = len(paths) - folders
        parts = []
        if files:
            parts.append(f"{files} file{'s' if files != 1 else ''}")
        if folders:
            parts.append(f"{folders} folder{'s' if folders != 1 else ''}")
        return "Add " + " and ".join(parts) if parts else "Nothing to add"

    def show_for(self, paths: Sequence[str], palette: Palette) -> None:
        """Cover the parent and describe the drop."""
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect().adjusted(8, 8, -8, -8))
        self.icon.show_glyph(Glyph.DROP, palette.accent)
        self.title.setText(self.describe(paths))
        self.raise_()
        self.show()
