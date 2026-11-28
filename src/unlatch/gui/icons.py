"""Line icons drawn for Unlatch, tinted to the current theme at runtime."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_STROKE = (
    'fill="none" stroke="{color}" stroke-width="1.75" '
    'stroke-linecap="round" stroke-linejoin="round"'
)


class Glyph(StrEnum):
    """Icon shapes as SVG bodies on a 24-unit grid."""

    LOCKED = (
        '<rect x="5" y="10.5" width="14" height="10" rx="2.5" {s}/>'
        '<path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" {s}/>'
        '<circle cx="12" cy="15.5" r="1.3" fill="{color}"/>'
    )
    UNLOCKED = (
        '<rect x="5" y="10.5" width="14" height="10" rx="2.5" {s}/>'
        '<path d="M8 10.5V8a4 4 0 0 1 7.75-1.4" {s}/>'
        '<path d="M9.5 15.5l1.75 1.75L14.75 13.75" {s}/>'
    )
    SEARCH = '<circle cx="10.5" cy="10.5" r="6" {s}/><path d="M15 15l5 5" {s}/>'
    REFRESH = (
        '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" {s}/><path d="M19.5 4.5v4.5H15" {s}/>'
    )
    ADD = '<path d="M12 5v14M5 12h14" {s}/>'
    CHEVRON = '<path d="M6.5 9.5L12 15l5.5-5.5" {s}/>'
    CLOSE = '<path d="M7 7l10 10M17 7L7 17" {s}/>'
    EXPAND = '<path d="M7 5.5l5 5 5-5" {s}/><path d="M7 13.5l5 5 5-5" {s}/>'
    COLLAPSE = '<path d="M7 10.5l5-5 5 5" {s}/><path d="M7 18.5l5-5 5 5" {s}/>'
    SHIELD = (
        '<path d="M12 3.5l7 2.75v5.5c0 4.25-3 7.5-7 8.75'
        '-4-1.25-7-4.5-7-8.75v-5.5z" {s}/>'
    )
    ALERT = (
        '<path d="M12 4l9 16H3z" {s}/><path d="M12 10v4.5" {s}/>'
        '<circle cx="12" cy="17.25" r="0.9" fill="{color}"/>'
    )
    DROP = (
        '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5" {s}/>'
        '<path d="M4.5 15.5v2.5a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-2.5" {s}/>'
    )
    FILES = (
        '<path d="M8 3.5h6.5L19 8v10a2 2 0 0 1-2 2H8'
        'a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2z" {s}/>'
        '<path d="M14.5 3.5V8H19" {s}/><path d="M3.5 7v12a3 3 0 0 0 3 3h9" {s}/>'
    )


class Icons:
    """Render glyphs to pixmaps and icons in a given color."""

    @staticmethod
    def svg(glyph: Glyph, color: QColor | str) -> str:
        """The glyph as a complete SVG document."""
        tint = QColor(color).name()
        body = glyph.value.replace("{s}", _STROKE).replace("{color}", tint)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
        )

    @classmethod
    def pixmap(
        cls, glyph: Glyph, color: QColor | str, size: int, ratio: float = 1.0
    ) -> QPixmap:
        """Render at ``size`` logical pixels for a screen ``ratio``."""
        edge = max(1, round(size * ratio))
        image = QImage(edge, edge, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        renderer = QSvgRenderer(QByteArray(cls.svg(glyph, color).encode("utf-8")))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, edge, edge))
        painter.end()
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(ratio)
        return pixmap

    @classmethod
    def icon(cls, glyph: Glyph, color: QColor | str, size: int = 16) -> QIcon:
        """An icon with crisp 1x and 2x renderings."""
        icon = QIcon()
        for ratio in (1.0, 2.0):
            icon.addPixmap(cls.pixmap(glyph, color, size, ratio))
        return icon
