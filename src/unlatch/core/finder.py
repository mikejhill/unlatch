"""Combine hold sources into one scan report."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Protocol

from unlatch.core.matching import TargetMatcher, TargetSpec
from unlatch.models import (
    Hold,
    HoldingProcess,
    ProcessDetails,
    ProcessIdentity,
    ScanReport,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class SourceResult:
    """Holds found by one source, keyed by PID."""

    holds: dict[int, list[Hold]] = field(default_factory=dict)
    inaccessible: set[int] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)

    def add(self, pid: int, hold: Hold) -> None:
        """Record one hold for a process."""
        self.holds.setdefault(pid, []).append(hold)


class HoldSource(Protocol):
    """Something that can find holds on the targets, such as open handles."""

    name: str

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Find holds on the matcher's targets, skipping excluded PIDs."""


class ProcessDirectory(Protocol):
    """Looks up facts about processes."""

    def identify(self, pid: int) -> ProcessIdentity:
        """Return the identity of a running process."""

    def describe(self, pid: int) -> ProcessDetails:
        """Return descriptive facts about a running process; never raises."""


class LockFinder:
    """Scan every source and group the holds by process."""

    def __init__(
        self,
        sources: Sequence[HoldSource],
        processes: ProcessDirectory,
        *,
        elevated: Callable[[], bool],
        exclude: Iterable[int] = (),
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._sources = tuple(sources)
        self._processes = processes
        self._elevated = elevated
        self._exclude = frozenset(exclude)
        self._clock = clock

    def scan(self, specs: Sequence[TargetSpec]) -> ScanReport:
        """Find every visible process that holds any of the targets."""
        started = self._clock()
        matcher = TargetMatcher(specs)
        holds: dict[int, set[Hold]] = {}
        inaccessible: set[int] = set()
        warnings: list[str] = []
        with ThreadPoolExecutor(
            max(len(self._sources), 1), thread_name_prefix="unlatch-source"
        ) as pool:
            results = list(
                pool.map(lambda s: s.collect(matcher, self._exclude), self._sources)
            )
        for result in results:
            for pid, found in result.holds.items():
                if pid not in self._exclude:
                    holds.setdefault(pid, set()).update(found)
            inaccessible.update(result.inaccessible)
            warnings.extend(result.warnings)
        processes = sorted(
            (
                HoldingProcess(
                    self._processes.identify(pid),
                    tuple(sorted(found)),
                    self._processes.describe(pid),
                )
                for pid, found in holds.items()
            ),
            key=lambda process: (process.name.casefold(), process.pid),
        )
        report = ScanReport(
            targets=matcher.targets,
            processes=tuple(processes),
            elevated=self._elevated(),
            inaccessible=len(inaccessible - holds.keys() - self._exclude),
            duration=self._clock() - started,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        logger.info(
            "Scan found %d holds in %d processes in %.3f s",
            report.hold_count,
            len(report.processes),
            report.duration,
        )
        return report
