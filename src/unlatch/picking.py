"""What a file picker should let the user choose."""

from __future__ import annotations

from enum import Enum


class PickMode(Enum):
    """The kinds of item an add picker offers."""

    ANY = "files or a folder"
    FILES = "files"
    FOLDER = "a folder"
