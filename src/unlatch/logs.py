"""Logging that works with and without a console.

``unlatch-gui`` and the Explorer menu run under ``pythonw.exe``, where
``sys.stdout`` and ``sys.stderr`` are None. Diagnostics then go to a log file.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
HANDLER_NAME = "unlatch"


class LogSetup:
    """Configure the root logger for the current process."""

    @staticmethod
    def log_file() -> Path:
        """Where windowed runs write their log."""
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "Unlatch" / "unlatch.log"

    @classmethod
    def configure(cls, level: str) -> logging.Handler:
        """Log to stderr when there is one, else to the log file."""
        handler: logging.Handler
        if sys.stderr is not None:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter("%(levelname)s %(name)s: %(message)s")
            )
        else:
            path = cls.log_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(path, encoding="utf-8", delay=True)
            handler.setFormatter(logging.Formatter(FORMAT))
        handler.set_name(HANDLER_NAME)
        root = logging.getLogger()
        for existing in list(root.handlers):
            if existing.get_name() == HANDLER_NAME:
                root.removeHandler(existing)
        root.addHandler(handler)
        root.setLevel(level)
        return handler
