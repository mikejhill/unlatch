"""Tests for the packaged version literal."""

from __future__ import annotations

import tomllib
from pathlib import Path

from unlatch import VERSION

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


class TestVersion:
    """The literal the release workflow bumps."""

    def test_matches_the_project_version(self) -> None:
        """The literal and pyproject.toml never drift apart."""
        project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]

        assert project["version"] == VERSION
