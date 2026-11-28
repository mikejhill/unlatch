"""Run scans off the UI thread and deliver results back to it."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence

from PySide6.QtCore import QObject, Signal

from unlatch.core.matching import TargetSpec
from unlatch.exceptions import AppError
from unlatch.models import ScanReport

logger = logging.getLogger(__name__)

type ScanFunction = Callable[[Sequence[TargetSpec]], ScanReport]


class ScanController(QObject):
    """Start background scans; only the newest scan's result is delivered."""

    started = Signal()
    finished = Signal(object)  # ScanReport
    failed = Signal(str)
    _done = Signal(int, object, str)

    def __init__(self, scan: ScanFunction, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._scan = scan
        self._generation = 0
        self._running = False
        self._pending: tuple[TargetSpec, ...] | None = None
        self._done.connect(self._on_done)

    @property
    def running(self) -> bool:
        """True while a scan is in progress."""
        return self._running

    def request(self, specs: Sequence[TargetSpec]) -> None:
        """Scan ``specs`` now, or right after the scan in progress."""
        if self._running:
            self._pending = tuple(specs)
            return
        self._start(tuple(specs))

    def _start(self, specs: tuple[TargetSpec, ...]) -> None:
        """Begin a scan on a daemon thread."""
        self._generation += 1
        self._running = True
        generation = self._generation
        self.started.emit()
        thread = threading.Thread(
            target=self._work,
            args=(generation, specs),
            name="unlatch-scan",
            daemon=True,
        )
        thread.start()

    def _work(self, generation: int, specs: tuple[TargetSpec, ...]) -> None:
        """Scan on the worker thread and post the outcome to the UI thread."""
        try:
            report = self._scan(specs)
        except AppError as err:
            self._post(generation, None, str(err))
        except Exception as err:
            logger.exception("Scan crashed")
            self._post(generation, None, f"Unexpected error: {err}")
        else:
            self._post(generation, report, "")

    def _post(self, generation: int, report: ScanReport | None, error: str) -> None:
        """Deliver to the UI thread, unless the window closed during the scan."""
        try:
            self._done.emit(generation, report, error)
        except RuntimeError:
            logger.debug("Scan finished after its window closed; result dropped")

    def _on_done(self, generation: int, report: object, error: str) -> None:
        """Deliver the newest result, then start any pending scan."""
        self._running = False
        if self._pending is not None:
            pending, self._pending = self._pending, None
            self._start(pending)
            return
        if generation != self._generation:
            return
        if isinstance(report, ScanReport):
            self.finished.emit(report)
        else:
            self.failed.emit(error)
