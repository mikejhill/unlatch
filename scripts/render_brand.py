"""Regenerate brand exports (PNG sizes, wordmarks, ICO) from docs/brand/icon.svg.

Run with ``uv run poe brand``. SVG is authoritative; every other file in
docs/brand and the packaged icons are derived from it.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QImageWriter,
    QPainter,
    QPainterPath,
)
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "docs" / "brand"
ASSETS = ROOT / "src" / "unlatch" / "assets"
PNG_SIZES = (16, 20, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 20, 24, 32, 48, 64, 128, 256)
INKS = {"light": "#1B2A4A", "dark": "#EEF2F8"}
WORD = "Unlatch"


class BrandRenderer:
    """Render the icon and wordmark into their exported forms."""

    def __init__(self) -> None:
        self._svg_text = (BRAND / "icon.svg").read_text(encoding="utf-8")
        self._renderer = QSvgRenderer(QByteArray(self._svg_text.encode("utf-8")))

    def icon_image(self, size: int) -> QImage:
        """Render the icon at ``size`` pixels with transparency."""
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        return image

    @staticmethod
    def png_bytes(image: QImage) -> bytes:
        """Encode an image as PNG."""
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        QImageWriter(buffer, QByteArray(b"png")).write(image)
        return bytes(data.data())

    def write_ico(self, path: Path) -> None:
        """Write a multi-size ICO with PNG-compressed frames."""
        frames = [self.png_bytes(self.icon_image(size)) for size in ICO_SIZES]
        header = struct.pack("<HHH", 0, 1, len(frames))
        offset = len(header) + 16 * len(frames)
        entries = b""
        for size, frame in zip(ICO_SIZES, frames, strict=True):
            edge = 0 if size >= 256 else size  # noqa: PLR2004 - 0 means 256 in ICO
            entries += struct.pack(
                "<BBBBHHII", edge, edge, 0, 0, 1, 32, len(frame), offset
            )
            offset += len(frame)
        path.write_bytes(header + entries + b"".join(frames))

    @staticmethod
    def word_path() -> QPainterPath:
        """Outline the wordmark lettering so it renders without fonts."""
        font = QFont("Segoe UI Semibold")
        font.setPixelSize(40)
        path = QPainterPath()
        path.addText(QPointF(0, 0), font, WORD)
        return path

    @staticmethod
    def svg_path_data(path: QPainterPath) -> str:
        """Convert a painter path to SVG path data."""
        commands: list[str] = []
        index = 0
        count = path.elementCount()
        while index < count:
            element = path.elementAt(index)
            if element.isMoveTo():
                commands.append(f"M{element.x:.2f} {element.y:.2f}")
                index += 1
            elif element.isLineTo():
                commands.append(f"L{element.x:.2f} {element.y:.2f}")
                index += 1
            else:  # CurveTo followed by two CurveToData elements
                c2 = path.elementAt(index + 1)
                end = path.elementAt(index + 2)
                commands.append(
                    f"C{element.x:.2f} {element.y:.2f} {c2.x:.2f} {c2.y:.2f} "
                    f"{end.x:.2f} {end.y:.2f}"
                )
                index += 3
        return " ".join(commands) + " Z"

    def wordmark_svg(self, ink: str) -> str:
        """Icon plus outlined lettering, as one SVG document."""
        word = self.word_path()
        bounds = word.boundingRect()
        x_offset = 76 - bounds.left()
        y_offset = 32 - (bounds.top() + bounds.height() / 2)
        width = round(76 + bounds.width() + 8)
        inner = self._svg_text.split(">", 1)[1].rsplit("</svg>", 1)[0]
        inner = inner.replace("<title>Unlatch</title>", "")
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 64" '
            f'width="{width}" height="64">\n  <title>{WORD}</title>\n'
            f"  <g>{inner}</g>\n"
            f'  <path transform="translate({x_offset:.2f} {y_offset:.2f})" '
            f'fill="{ink}" d="{self.svg_path_data(word)}"/>\n</svg>\n'
        )

    @staticmethod
    def render_svg(svg: str, scale: float) -> QImage:
        """Rasterize an SVG document at ``scale`` times its intrinsic size."""
        renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        size = renderer.defaultSize()
        image = QImage(
            round(size.width() * scale),
            round(size.height() * scale),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)
        painter.end()
        return image

    @classmethod
    def main(cls) -> None:
        """Start Qt (needed for fonts) and render everything."""
        application = QGuiApplication(sys.argv[:1])
        cls().run()
        application.quit()

    def run(self) -> None:
        """Write every derived asset."""
        for size in PNG_SIZES:
            self.icon_image(size).save(str(BRAND / f"icon-{size}.png"))
        self.write_ico(BRAND / "unlatch.ico")
        ASSETS.mkdir(parents=True, exist_ok=True)
        self.write_ico(ASSETS / "unlatch.ico")
        (ASSETS / "unlatch.svg").write_text(self._svg_text, encoding="utf-8")
        for theme, ink in INKS.items():
            svg = self.wordmark_svg(ink)
            (BRAND / f"wordmark-{theme}.svg").write_text(svg, encoding="utf-8")
            self.render_svg(svg, 2).save(str(BRAND / f"wordmark-{theme}.png"))


if __name__ == "__main__":
    BrandRenderer.main()
