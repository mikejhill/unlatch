"""Tests for the stall guard that abandons blocking calls."""

from __future__ import annotations

import itertools
import threading

import pytest

from unlatch.core.watchdog import StallGuard


class TestStallGuard:
    """Tests for StallGuard."""

    def test_returns_results_in_order_and_drops_none(self) -> None:
        """Every non-None result is kept, paired with its item, in order."""
        guard = StallGuard(stall_timeout=1.0)

        outcome = guard.run([1, 2, 3, 4], lambda n: n * 10 if n % 2 == 0 else None)

        assert outcome.results == [(2, 20), (4, 40)]
        assert outcome.stalled == []
        assert outcome.failed == []

    def test_empty_batch(self) -> None:
        """An empty batch returns an empty outcome without starting a worker."""
        outcome = StallGuard().run([], lambda n: n)

        assert (outcome.results, outcome.stalled, outcome.failed) == ([], [], [])

    def test_failed_calls_are_recorded_and_batch_continues(self) -> None:
        """An exception marks the item failed; later items still run."""

        def call(item: int) -> int:
            if item == 2:
                raise OSError("boom")
            return item

        outcome = StallGuard(stall_timeout=1.0).run([1, 2, 3], call)

        assert outcome.results == [(1, 1), (3, 3)]
        assert outcome.failed == [2]

    def test_stalled_call_is_abandoned_and_batch_continues(self) -> None:
        """A call that blocks is skipped after the timeout; the rest complete."""
        release = threading.Event()

        def call(item: str) -> str:
            if item == "hang":
                release.wait(10)
            return item.upper()

        try:
            outcome = StallGuard(stall_timeout=0.1, poll_interval=0.01).run(
                ["a", "hang", "b"], call
            )
        finally:
            release.set()

        assert outcome.stalled == ["hang"]
        assert outcome.results == [("a", "A"), ("b", "B")]

    def test_stall_on_last_item_ends_batch(self) -> None:
        """When the final item stalls, the guard returns without it."""
        release = threading.Event()

        def call(item: int) -> int:
            if item == 2:
                release.wait(10)
            return item

        try:
            outcome = StallGuard(stall_timeout=0.1, poll_interval=0.01).run(
                [1, 2], call
            )
        finally:
            release.set()

        assert outcome.results == [(1, 1)]
        assert outcome.stalled == [2]

    def test_abandoned_worker_result_is_discarded(self) -> None:
        """A stalled call that later returns does not add a late result."""
        release = threading.Event()
        finished = threading.Event()

        def call(item: int) -> int:
            if item == 1:
                release.wait(10)
                finished.set()
            return item

        guard = StallGuard(stall_timeout=0.1, poll_interval=0.01)
        outcome = guard.run([1, 2], call)
        release.set()
        finished.wait(5)

        assert outcome.results == [(2, 2)]
        assert outcome.stalled == [1]

    def test_consecutive_stalls(self) -> None:
        """Several stalled items in a row are each skipped."""
        release = threading.Event()

        def call(item: int) -> int:
            if item < 3:
                release.wait(10)
            return item

        try:
            outcome = StallGuard(stall_timeout=0.05, poll_interval=0.01).run(
                [1, 2, 3], call
            )
        finally:
            release.set()

        assert outcome.stalled == [1, 2]
        assert outcome.results == [(3, 3)]

    def test_slow_calls_below_timeout_are_not_stalled(self) -> None:
        """Calls that finish within the timeout are kept even when slow."""
        guard = StallGuard(stall_timeout=0.5, poll_interval=0.01)

        outcome = guard.run([1, 2], lambda n: threading.Event().wait(0.05) and n)

        assert outcome.stalled == []
        assert [item for item, _ in outcome.results] == [1, 2]

    @pytest.mark.parametrize(
        ("stall", "poll"), [(0, 0.1), (0.1, 0), (-1, 0.1), (0.1, -1)]
    )
    def test_rejects_non_positive_timeouts(self, stall: float, poll: float) -> None:
        """Zero or negative timeouts are configuration errors."""
        with pytest.raises(ValueError, match="must be positive"):
            StallGuard(stall_timeout=stall, poll_interval=poll)

    def test_uses_injected_clock(self) -> None:
        """Stall detection reads the injected clock, not wall time."""
        ticks = itertools.count(0, 100)
        release = threading.Event()

        def call(item: int) -> int:
            if item == 1:
                release.wait(10)
            return item

        try:
            outcome = StallGuard(
                stall_timeout=50, poll_interval=0.01, clock=lambda: next(ticks)
            ).run([1, 2], call)
        finally:
            release.set()

        assert outcome.stalled == [1]
