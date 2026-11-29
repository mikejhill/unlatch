"""Tests for how the GUI application starts."""

from __future__ import annotations

import threading

import pytest

from tests.builders import FILE, FakeHandles, FakeProcesses, LiveSource, holding
from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.core.matching import TargetSpec
from unlatch.engine import Engine
from unlatch.gui.app import DeferredEngine
from unlatch.models import Hold, HoldKind

pytestmark = pytest.mark.ux


class CountingFactory:
    """Builds a fake engine and counts how often it was asked to."""

    def __init__(self) -> None:
        self.calls = 0
        processes = FakeProcesses.of([holding().identity])
        self.handles = FakeHandles({(100, 0x40): FILE})
        source = LiveSource(processes, self.handles)
        self.engine = Engine(
            LockFinder([source], processes, elevated=lambda: False),
            LockActions(processes, self.handles),
            lambda: False,
        )

    def __call__(self) -> Engine:
        """Return the engine."""
        self.calls += 1
        return self.engine


class TestDeferredEngine:
    """The engine is built on first use, once."""

    def test_nothing_is_built_until_first_use(self) -> None:
        """Creating the wrapper costs nothing."""
        factory = CountingFactory()

        DeferredEngine(factory)

        assert factory.calls == 0

    def test_scan_builds_once_and_delegates(self) -> None:
        """Every scan uses the same engine."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)
        spec = TargetSpec.of(FILE, is_dir=False)

        reports = [deferred.scan([spec]) for _ in range(3)]

        assert factory.calls == 1
        assert [len(r.processes) for r in reports] == [1, 1, 1]

    def test_concurrent_first_use_builds_once(self) -> None:
        """Scans racing on worker threads still share one engine."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)
        threads = [threading.Thread(target=deferred.get) for _ in range(8)]

        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert factory.calls == 1

    def test_actions_reach_the_engine(self) -> None:
        """Closing a handle goes through the engine's verified actions."""
        factory = CountingFactory()
        deferred = DeferredEngine(factory)

        deferred.release(holding(), Hold(FILE, HoldKind.HANDLE, 0x40))

        assert factory.handles.closed == [(100, 0x40)]
