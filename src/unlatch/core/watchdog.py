"""Run a batch of possibly blocking calls, abandoning any call that stalls.

Some Windows calls (resolving the name of certain handles) can block forever
and cannot be cancelled. :class:`StallGuard` runs the batch on a worker
thread. When one call exceeds the stall timeout, the guard abandons that
worker (it stays blocked as a daemon thread), records the item as stalled,
and continues the batch on a fresh worker from the next item.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BatchOutcome[T, R]:
    """Results of a guarded batch."""

    results: list[tuple[T, R]] = field(default_factory=list)
    stalled: list[T] = field(default_factory=list)
    failed: list[T] = field(default_factory=list)


class _Batch[T, R]:
    """State shared by the supervisor and its successive workers."""

    def __init__(
        self,
        items: Sequence[T],
        call: Callable[[T], R | None],
        clock: Callable[[], float],
    ) -> None:
        self.items = items
        self.call = call
        self.clock = clock
        self.outcome: BatchOutcome[T, R] = BatchOutcome()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.generation = 0
        self.position = 0
        self.started = 0.0
        self.busy = False
        self.finished = False

    def start_worker(self) -> None:
        """Start a daemon worker that continues the batch for this generation."""
        worker = threading.Thread(
            target=self.work,
            args=(self.generation,),
            name=f"unlatch-guard-{self.generation}",
            daemon=True,
        )
        worker.start()

    def abandon_current(self) -> bool:
        """Skip the stalled item; True if items remain. Caller holds the lock."""
        stalled_item = self.items[self.position]
        self.outcome.stalled.append(stalled_item)
        logger.debug("Abandoning a stalled call on item %r", stalled_item)
        self.generation += 1
        self.position += 1
        self.busy = False
        return self.position < len(self.items)

    def work(self, generation: int) -> None:
        """Process items until the batch ends or this worker is abandoned."""
        while True:
            item = self._next(generation)
            if item is None:
                return
            failed = False
            result: R | None = None
            try:
                result = self.call(item[0])
            except Exception:
                logger.debug("Guarded call failed on %r", item[0], exc_info=True)
                failed = True
            if not self._record(generation, item[0], result, failed=failed):
                return

    def _next(self, generation: int) -> tuple[T] | None:
        """Claim the next item, or return None when this worker should stop."""
        with self.lock:
            if self.generation != generation:
                return None
            if self.position >= len(self.items):
                self.finished = True
                self.wake.set()
                return None
            self.started = self.clock()
            self.busy = True
            return (self.items[self.position],)

    def _record(
        self, generation: int, item: T, result: R | None, *, failed: bool
    ) -> bool:
        """Store one result; False if this worker was abandoned meanwhile."""
        with self.lock:
            if self.generation != generation:
                return False
            self.busy = False
            self.position += 1
            if failed:
                self.outcome.failed.append(item)
            elif result is not None:
                self.outcome.results.append((item, result))
            return True


class StallGuard:
    """Supervise a batch so that one stalled call cannot stop the whole batch."""

    def __init__(
        self,
        stall_timeout: float = 0.5,
        poll_interval: float = 0.02,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if stall_timeout <= 0 or poll_interval <= 0:
            raise ValueError("Timeouts must be positive")
        self._stall_timeout = stall_timeout
        self._poll_interval = poll_interval
        self._clock = clock

    def run[T, R](
        self, items: Sequence[T], call: Callable[[T], R | None]
    ) -> BatchOutcome[T, R]:
        """Apply ``call`` to every item; None results are dropped."""
        batch: _Batch[T, R] = _Batch(items, call, self._clock)
        if not items:
            return batch.outcome
        batch.start_worker()
        while True:
            batch.wake.wait(self._poll_interval)
            batch.wake.clear()
            with batch.lock:
                if batch.finished:
                    return batch.outcome
                stalled = batch.busy and (
                    self._clock() - batch.started >= self._stall_timeout
                )
                if not stalled:
                    continue
                if not batch.abandon_current():
                    return batch.outcome
            batch.start_worker()
