"""Unlatch: find and free whatever is holding a file or folder on Windows."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    VERSION = version("unlatch")
except PackageNotFoundError:  # Running from a source tree without metadata
    VERSION = "0.0.0+unknown"

APP_NAME = "Unlatch"

__all__ = ["APP_NAME", "VERSION"]
