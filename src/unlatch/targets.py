"""Turn user-supplied paths into validated scan targets."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from unlatch.core.matching import TargetSpec, WindowsPath
from unlatch.exceptions import TargetError


class TargetResolver:
    """Resolve paths against the file system and remember every spelling."""

    def resolve(self, paths: Sequence[str]) -> list[TargetSpec]:
        """Return one spec per distinct existing path.

        Raises:
            TargetError: A path is empty or does not exist.
        """
        specs: dict[str, TargetSpec] = {}
        for raw in paths:
            spec = self.resolve_one(raw)
            specs.setdefault(WindowsPath.key(spec.target.path), spec)
        return list(specs.values())

    @staticmethod
    def resolve_one(raw: str) -> TargetSpec:
        """Resolve one path, keeping the user's spelling for display."""
        text = raw.strip().strip('"')
        if not text:
            raise TargetError("An empty path was given")
        path = Path(text).expanduser().absolute()
        if not path.exists():
            raise TargetError(f"No such file or folder: {text}")
        # realpath follows links, SUBST drives, and 8.3 short names
        real = os.path.realpath(path)
        aliases = (real,) if WindowsPath.key(real) != WindowsPath.key(str(path)) else ()
        return TargetSpec.of(str(path), is_dir=path.is_dir(), aliases=aliases)
