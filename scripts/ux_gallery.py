"""Render the window's key states in light and dark for design review.

Run with ``uv run poe ux-gallery``. Images go to ``docs/ux/gallery`` (not
committed); CI uploads them as an artifact. ``--readme`` also refreshes the
README screenshots in ``docs/images``.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.builders import (  # noqa: E402 - needs the repository on sys.path
    FILE,
    FakeHandles,
    FakeProcesses,
    identity,
)
from tests.ux.test_journeys import Machine  # noqa: E402
from unlatch.core.matching import TargetSpec  # noqa: E402
from unlatch.exceptions import PlatformError  # noqa: E402
from unlatch.gui.window import MainWindow, WindowServices  # noqa: E402
from unlatch.models import ScanReport  # noqa: E402

GALLERY = ROOT / "docs" / "ux" / "gallery"
IMAGES = ROOT / "docs" / "images"
SCHEMES = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
FOLDER = r"C:\work\Quarterly report"


class Gallery:
    """Render each state of the window into PNG files."""

    def __init__(self, app: QApplication, out: Path) -> None:
        self._app = app
        self._out = out

    @staticmethod
    def machine() -> Machine:
        """Three processes holding a document and a folder."""
        processes = FakeProcesses.of(
            [
                identity(4312, "WINWORD.EXE", user=r"CONTOSO\avery"),
                identity(9120, "explorer.exe", user=r"CONTOSO\avery"),
                identity(5568, "pwsh.exe", user=r"CONTOSO\avery"),
            ]
        )
        handles = FakeHandles(
            {
                (4312, 0x8C4): FILE,
                (5568, 0x2A0): FOLDER,
                (5568, 0x2A4): FOLDER + r"\notes.txt",
            },
            access={
                (4312, 0x8C4): 0x0012_019F,
                (5568, 0x2A0): 0x0010_0001,
                (5568, 0x2A4): 0x0012_0089,
            },
        )
        machine = Machine(processes, handles, {9120: FILE})
        machine.hidden = {7, 8, 9}
        return machine

    def _settle(self, window: MainWindow) -> None:
        """Process events until the window has shown a report."""
        while window.report is None:
            self._app.processEvents()
        self._app.processEvents()

    def _window(self, services: WindowServices | None = None) -> MainWindow:
        """A shown window over the gallery machine."""
        window = MainWindow(services or self.machine().services())
        window.resize(920, 600)
        window.show()
        self._app.processEvents()
        return window

    def render(self, scheme: str) -> list[Path]:
        """Render every state in one color scheme."""
        self._app.styleHints().setColorScheme(SCHEMES[scheme])
        saved: list[Path] = []

        def save(window: MainWindow, state: str) -> None:
            path = self._out / f"{scheme}-{state}.png"
            window.grab().save(str(path))
            saved.append(path)
            window.close()

        save(self._window(), "empty")
        held = self._window()
        held.add_paths([FILE, FOLDER])
        self._settle(held)
        self._select_first_hold(held)
        save(held, "results")
        narrow = self._window()
        narrow.add_paths([FILE, FOLDER])
        self._settle(narrow)
        narrow.resize(narrow.minimumWidth(), 520)
        self._app.processEvents()
        save(narrow, "narrow")
        many = self._window()
        many.add_paths(
            [FILE, FOLDER] + [rf"C:\work\notes-{n:02}.txt" for n in range(1, 25)]
        )
        self._settle(many)
        many.tree.selectAll()
        self._app.processEvents()
        save(many, "many")
        dragging = self._window()
        dragging.add_paths([FILE])
        self._settle(dragging)
        mime = QMimeData()
        mime.setUrls(
            [QUrl.fromLocalFile(str(ROOT / "README.md")), QUrl.fromLocalFile(str(ROOT))]
        )
        dragging.dragEnterEvent(
            QDragEnterEvent(
                QPointF(40, 40),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self._app.processEvents()
        save(dragging, "drop")
        free = self._window()
        free.add_paths([r"C:\work\budget.xlsx"])
        self._settle(free)
        save(free, "free")
        failing = self._window(self._failing_services())
        failing.add_paths([FILE])
        while failing.current_page() != 4:  # noqa: PLR2004 - Page.ERROR
            self._app.processEvents()
        save(failing, "error")
        return saved

    def _select_first_hold(self, window: MainWindow) -> None:
        """Select a hold row, as a user reviewing what a process holds would."""
        last = window.tree.topLevelItem(window.tree.topLevelItemCount() - 1)
        child = last.child(0) if last is not None else None
        if child is not None:
            window.tree.setCurrentItem(child)
        self._app.processEvents()

    def _failing_services(self) -> WindowServices:
        """Services whose scan always fails."""
        base = self.machine().services()

        def scan(_specs: Sequence[TargetSpec]) -> ScanReport:
            raise PlatformError("The system handle table could not be read.")

        fail: Callable[[Sequence[TargetSpec]], ScanReport] = scan
        return WindowServices(fail, base.actions, base.resolve, base.elevated)

    @classmethod
    def main(cls, argv: Sequence[str]) -> int:
        """Render both schemes; optionally refresh the README screenshots."""
        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("--readme", action="store_true")
        args = parser.parse_args(argv)
        GALLERY.mkdir(parents=True, exist_ok=True)
        app = QApplication(sys.argv[:1])
        gallery = cls(app, GALLERY)
        for scheme in SCHEMES:
            for path in gallery.render(scheme):
                sys.stdout.write(f"{path.relative_to(ROOT)}\n")
        if args.readme:
            IMAGES.mkdir(parents=True, exist_ok=True)
            for scheme in SCHEMES:
                shutil.copyfile(
                    GALLERY / f"{scheme}-results.png", IMAGES / f"window-{scheme}.png"
                )
        app.quit()
        return 0


if __name__ == "__main__":
    sys.exit(Gallery.main(sys.argv[1:]))
