"""Choose files and folders to add: the Windows picker, or Qt's elsewhere."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QFileDialog, QWidget

from unlatch.exceptions import AppError

logger = logging.getLogger(__name__)


class Pickers:
    """The default add picker for the window."""

    @classmethod
    def pick(cls, parent: QWidget) -> list[str]:
        """Show the picker for files and folders; [] when cancelled."""
        if sys.platform == "win32":
            from unlatch.native.picker import FilePicker  # noqa: PLC0415

            try:
                owner = int(parent.window().winId())
                return FilePicker().pick(owner)
            except AppError:
                logger.warning("The Windows picker failed; using Qt's", exc_info=True)
        return cls.qt_pick(parent)

    @staticmethod
    def qt_pick(parent: QWidget) -> list[str]:
        """Qt's dialog, used only if the Windows one fails: files only."""
        paths, _ = QFileDialog.getOpenFileNames(parent, "Add files")
        return list(paths)
