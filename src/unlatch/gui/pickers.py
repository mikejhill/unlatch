"""Choose files and folders to add: the Windows picker, or Qt's elsewhere."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QFileDialog, QWidget

from unlatch.exceptions import AppError
from unlatch.picking import PickMode

logger = logging.getLogger(__name__)


class Pickers:
    """The default add picker for the window."""

    @classmethod
    def pick(cls, mode: PickMode, parent: QWidget) -> list[str]:
        """Show a picker for ``mode``; [] when cancelled."""
        if sys.platform == "win32":
            from unlatch.native.picker import FilePicker  # noqa: PLC0415

            try:
                owner = int(parent.window().winId())
                return FilePicker().pick(mode, owner)
            except AppError:
                logger.warning("The Windows picker failed; using Qt's", exc_info=True)
        return cls.qt_pick(mode, parent)

    @staticmethod
    def qt_pick(mode: PickMode, parent: QWidget) -> list[str]:
        """Qt's dialog: files, or a folder when ``mode`` asks for one."""
        if mode is PickMode.FOLDER:
            folder = QFileDialog.getExistingDirectory(parent, "Add folder")
            return [folder] if folder else []
        paths, _ = QFileDialog.getOpenFileNames(parent, "Add files")
        return list(paths)
