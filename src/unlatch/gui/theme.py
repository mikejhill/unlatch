"""Colors and the style sheet, for the light and dark Windows color schemes."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication


@dataclass(frozen=True, slots=True)
class Palette:
    """Named colors for one color scheme."""

    window: str
    surface: str
    raised: str
    border: str
    text: str
    muted: str
    accent: str
    accent_text: str
    danger: str
    danger_text: str
    success: str
    warning: str
    selection: str
    group: str


LIGHT = Palette(
    window="#F4F5F8",
    surface="#FFFFFF",
    raised="#EEF0F4",
    border="#DADDE4",
    text="#1B2A4A",
    muted="#5C6577",
    accent="#8F5C00",
    accent_text="#FFFFFF",
    danger="#C42B1C",
    danger_text="#FFFFFF",
    success="#107C41",
    warning="#9A6700",
    selection="#E7ECF7",
    group="#F1F4FA",
)

DARK = Palette(
    window="#1C1D21",
    surface="#25272C",
    raised="#2E3036",
    border="#3A3D45",
    text="#EEF2F8",
    muted="#A2AABA",
    accent="#F2B33D",
    accent_text="#1B2A4A",
    danger="#F1707A",
    danger_text="#1C1D21",
    success="#5CC98C",
    warning="#F2B33D",
    selection="#33405A",
    group="#2A3241",
)


class Theme:
    """Pick the palette for the system color scheme and build the style sheet."""

    @staticmethod
    def current() -> Palette:
        """The palette matching Windows' app color scheme."""
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return DARK
        return LIGHT

    @staticmethod
    def rgba(color: str, alpha: int) -> str:
        """Convert a ``#RRGGBB`` color and an alpha (0 to 255) for a style sheet."""
        red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
        return f"rgba({red}, {green}, {blue}, {alpha})"

    @staticmethod
    def style_sheet(p: Palette) -> str:
        """The window's style sheet for palette ``p``."""
        return f"""
        QMainWindow, #central {{ background: {p.window}; }}
        QWidget {{ color: {p.text}; }}
        #card {{
            background: {p.surface};
            border: 1px solid {p.border};
            border-radius: 10px;
        }}
        #targetName {{ font-size: 10.5pt; font-weight: 600; }}
        #muted, #summaryDetail, #pageDetail, #targetPath {{ color: {p.muted}; }}
        #headline {{ font-size: 11.5pt; font-weight: 600; }}
        #pageTitle {{ font-size: 15pt; font-weight: 600; }}
        #elevationBanner {{
            background: {p.raised};
            border-radius: 8px;
        }}
        #elevationBanner QLabel {{ color: {p.muted}; }}
        QPushButton, QToolButton {{
            background: {p.surface};
            border: 1px solid {p.border};
            border-radius: 6px;
            padding: 5px 12px;
        }}
        QToolButton {{ padding: 5px 8px; }}
        QPushButton:hover, QToolButton:hover {{ background: {p.raised}; }}
        QPushButton:disabled {{ color: {p.muted}; }}
        QPushButton#splitMain {{
            border-top-right-radius: 0;
            border-bottom-right-radius: 0;
            border-right: none;
        }}
        QPushButton#splitMenu {{
            border-top-left-radius: 0;
            border-bottom-left-radius: 0;
            padding: 5px 7px;
        }}
        QPushButton#splitMenu:pressed, QPushButton#splitMenu:checked {{
            background: {p.selection};
        }}
        QPushButton#primary {{
            background: {p.accent};
            color: {p.accent_text};
            border-color: {p.accent};
            font-weight: 600;
        }}
        QPushButton#danger {{
            background: {p.danger};
            color: {p.danger_text};
            border-color: {p.danger};
            font-weight: 600;
        }}
        QPushButton#danger:disabled {{
            background: {p.raised};
            color: {p.muted};
            border-color: {p.border};
        }}
        QPushButton#elevate {{
            color: {p.accent};
            border-color: {p.accent};
            font-weight: 600;
            padding: 3px 10px;
        }}
        QPushButton#link {{
            border: none;
            background: transparent;
            color: {p.accent};
            padding: 2px 4px;
            font-weight: 600;
        }}
        QLineEdit {{
            background: {p.surface};
            border: 1px solid {p.border};
            border-radius: 6px;
            padding: 5px 8px;
            selection-background-color: {p.selection};
        }}
        QLineEdit:focus {{ border-color: {p.accent}; }}
        QTreeWidget, QListWidget {{
            background: {p.surface};
            border: 1px solid {p.border};
            border-radius: 10px;
            padding: 4px;
            outline: none;
        }}
        QListWidget#targets {{ border: none; padding: 0; background: transparent; }}
        QTreeWidget::item {{ padding: 1px 4px; border: none; }}
        QTreeWidget {{ show-decoration-selected: 1; }}
        QTreeWidget::item:hover {{ background: {p.raised}; }}
        QTreeWidget::item:selected {{
            background: {p.selection};
            color: {p.text};
        }}
        #chip {{
            background: {p.raised};
            border: 1px solid {p.border};
            border-radius: 12px;
        }}
        QToolButton#chipRemove {{
            border: none;
            background: transparent;
            padding: 0 6px;
            color: {p.muted};
            font-weight: 600;
        }}
        QToolButton#chipRemove:hover {{ color: {p.danger}; }}
        QToolButton#chipMore {{ border-radius: 12px; padding: 3px 10px; }}
        QToolButton#chipMore::menu-indicator {{ image: none; width: 0; }}
        #dropOverlay {{
            background: {Theme.rgba(p.window, 250)};
            border: 2px dashed {p.accent};
            border-radius: 12px;
        }}
        #dropTitle {{ font-size: 15pt; font-weight: 600; }}
        #dropDetail {{ color: {p.muted}; }}
        QHeaderView::section {{
            background: {p.surface};
            color: {p.muted};
            border: none;
            border-bottom: 1px solid {p.border};
            padding: 4px 4px;
            font-weight: 600;
        }}
        QStatusBar {{ color: {p.muted}; }}
        QStatusBar::item {{ border: none; }}
        QProgressBar {{
            background: {p.raised};
            border: none;
            border-radius: 3px;
            max-height: 6px;
        }}
        QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}
        QMenu {{
            background: {p.surface};
            border: 1px solid {p.border};
            border-radius: 8px;
            padding: 4px;
        }}
        QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
        QMenu::item:selected {{ background: {p.selection}; }}
        QMenu::item:disabled {{ color: {p.muted}; }}
        QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 6px; }}
        """
