"""Shared pytest configuration: native-test gating and UX snapshots."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings
from PySide6.QtWidgets import QWidget

NATIVE_DIRS = ("integration", "e2e", "perf")

# Child processes started by tests must not register the real Explorer entry
os.environ.setdefault("UNLATCH_NO_SHELL_SYNC", "1")

# mutmut runs the suite several times in one process, so the same test method
# is called from different instances; derandomize so every run sees the same
# examples and a mutant's verdict does not depend on luck.
settings.register_profile(
    "mutation",
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.differing_executors],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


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
