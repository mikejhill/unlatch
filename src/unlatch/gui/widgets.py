"""Building blocks of the main window: cards, the summary, and state pages."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from unlatch.gui.icons import Glyph, Icons
from unlatch.gui.theme import Palette


class Card(QFrame):
    """A rounded surface that groups related content."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, on=True)


class GlyphLabel(QLabel):
    """A label that shows one glyph and re-tints it when the theme changes."""

    def __init__(self, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self._glyph = Glyph.LOCKED
        self._color = "#000000"
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    @property
    def glyph(self) -> Glyph:
        """The glyph on show."""
        return self._glyph

    def show_glyph(self, glyph: Glyph, color: str) -> None:
        """Draw ``glyph`` in ``color``."""
        self._glyph, self._color = glyph, color
        ratio = self.devicePixelRatioF() or 1.0
        self.setPixmap(Icons.pixmap(glyph, color, self._size, ratio))


class SummaryCard(Card):
    """The answer: a status icon, a headline, details, and visibility."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.icon = GlyphLabel(36, self)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.headline = QLabel(self)
        self.headline.setObjectName("headline")
        self.headline.setWordWrap(True)
        self.headline.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.detail = QLabel(self)
        self.detail.setObjectName("summaryDetail")
        self.detail.setWordWrap(True)
        text.addWidget(self.headline)
        text.addWidget(self.detail)
        row.addLayout(text, 1)
        self.refresh_button = QPushButton("&Refresh", self)
        self.refresh_button.setToolTip("Check again (F5)")
        row.addWidget(self.refresh_button, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(row)
        self.banner = self._build_banner()
        outer.addWidget(self.banner)

    def _build_banner(self) -> QFrame:
        """The not-elevated notice with its one-click remedy."""
        banner = QFrame(self)
        banner.setObjectName("elevationBanner")
        banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, on=True)
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 6, 6, 6)
        row.setSpacing(8)
        self.shield = GlyphLabel(16, banner)
        row.addWidget(self.shield)
        self.banner_text = QLabel(
            "Processes started by other users or as administrator are hidden.",
            banner,
        )
        self.banner_text.setWordWrap(True)
        row.addWidget(self.banner_text, 1)
        self.elevate_button = QPushButton("Restart as administrator", banner)
        self.elevate_button.setObjectName("link")
        self.elevate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self.elevate_button)
        return banner

    def set_hidden(self, count: int) -> None:
        """Say how many processes the scan could not inspect, and why."""
        if count > 0:
            noun = "process" if count == 1 else "processes"
            verb = "is" if count == 1 else "are"
            text = (
                f"{count} {noun} started by other users or as administrator "
                f"{verb} hidden and could also hold these items."
            )
        else:
            text = "Processes started by other users or as administrator are hidden."
        self.banner_text.setText(text)
        self.banner_text.setToolTip(
            "Without administrator rights, Windows does not let Unlatch look "
            "inside these processes. Restart as administrator to include them."
        )

    def retint(self, palette: Palette) -> None:
        """Re-draw the icons for a new palette."""
        self.shield.show_glyph(Glyph.SHIELD, palette.muted)
        self.icon.show_glyph(self.icon.glyph, self._tone(self.icon.glyph, palette))

    @staticmethod
    def _tone(glyph: Glyph, palette: Palette) -> str:
        """The color that goes with a status glyph."""
        return {
            Glyph.LOCKED: palette.warning,
            Glyph.UNLOCKED: palette.success,
            Glyph.ALERT: palette.danger,
        }.get(glyph, palette.muted)

    def show_status(
        self, glyph: Glyph, headline: str, detail: str, palette: Palette
    ) -> None:
        """Set the icon, headline, and detail together."""
        self.icon.show_glyph(glyph, self._tone(glyph, palette))
        self.headline.setText(headline)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))


class StatePage(QWidget):
    """A centered message for the empty, free, and error states."""

    def __init__(
        self, glyph: Glyph, title: str, detail: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._glyph = glyph
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addStretch(1)
        self.icon = GlyphLabel(56, self)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(6)
        self.title = QLabel(title, self)
        self.title.setObjectName("pageTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)
        self.detail = QLabel(detail, self)
        self.detail.setObjectName("pageDetail")
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.detail)
        row = QHBoxLayout()
        row.addStretch(1)
        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(8)
        row.addLayout(self._buttons)
        row.addStretch(1)
        layout.addSpacing(8)
        layout.addLayout(row)
        layout.addStretch(2)

    def add_button(self, button: QPushButton) -> None:
        """Add a centered button below the message."""
        self._buttons.addWidget(button)

    def retint(self, color: str) -> None:
        """Re-draw the icon in ``color``."""
        self.icon.show_glyph(self._glyph, color)


class SplitButton(QWidget):
    """A button with a default action and a separate chevron for more choices.

    The two click targets sit side by side with a divider between them, as in
    the Windows split button: the main part runs the default action, and the
    chevron opens a menu of related actions.
    """

    def __init__(self, text: str, menu: QMenu, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.menu = menu
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.main = QPushButton(text, self)
        self.main.setObjectName("splitMain")
        self.chevron = QPushButton(self)
        self.chevron.setObjectName("splitMenu")
        self.chevron.setAccessibleName(f"More {text.rstrip('…').lower()} options")
        self.chevron.setToolTip("More options (Alt+Down)")
        self.chevron.clicked.connect(self.open_menu)
        row.addWidget(self.main)
        row.addWidget(self.chevron)

    def open_menu(self) -> None:
        """Show the menu under the whole button, aligned to its left edge."""
        self.chevron.setDown(True)
        self.menu.exec(self.mapToGlobal(QPoint(0, self.height())))
        self.chevron.setDown(False)

    def retint(self, color: str) -> None:
        """Draw the icons in ``color``."""
        self.main.setIcon(Icons.icon(Glyph.ADD, color))
        self.chevron.setIcon(Icons.icon(Glyph.CHEVRON, color, 12))

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Alt+Down or F4 opens the menu, as on Windows."""
        alt_down = (
            event.key() == Qt.Key.Key_Down
            and event.modifiers() & Qt.KeyboardModifier.AltModifier
        )
        if alt_down or event.key() == Qt.Key.Key_F4:
            self.open_menu()
            return
        super().keyPressEvent(event)
