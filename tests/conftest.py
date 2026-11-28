"""Shared pytest configuration: native-test gating and UX snapshots."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QWidget

NATIVE_DIRS = ("integration", "e2e", "perf")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the UX snapshot directory option."""
    parser.addoption(
        "--ux-snapshots",
        default=None,
        help="save a PNG of each UX journey step into this directory",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Mark Windows-only suites native, and skip them on other platforms."""
    del config
    skip = pytest.mark.skip(reason="needs Windows")
    for item in items:
        parts = Path(str(item.path)).parts
        if any(name in parts for name in NATIVE_DIRS):
            item.add_marker(pytest.mark.native)
        if item.get_closest_marker("native") and sys.platform != "win32":
            item.add_marker(skip)


@pytest.fixture
def snapshot(request: pytest.FixtureRequest) -> Callable[[QWidget, str], None]:
    """Save a widget image when --ux-snapshots is given; otherwise do nothing."""
    folder = request.config.getoption("--ux-snapshots")

    def save(widget: QWidget, step: str) -> None:
        if not folder:
            return
        target = Path(str(folder))
        target.mkdir(parents=True, exist_ok=True)
        name = f"{request.node.name}-{step}.png".replace("[", "-").replace("]", "")
        widget.grab().save(str(target / name))

    return save
