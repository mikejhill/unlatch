"""Performance budgets: Unlatch must feel instant on a busy machine.

Budgets are several times the time measured on a development laptop, so they
fail on real regressions (an accidental per-entry decode, a quadratic match)
rather than on a slow CI runner.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.holder import Holder
from unlatch.core.handle_table import HandleEntry, HandleTable
from unlatch.core.matching import TargetMatcher, TargetSpec
from unlatch.engine import Engine
from unlatch.targets import TargetResolver

pytestmark = pytest.mark.perf

LARGE_TABLE = 2_000_000
FILE_TYPE = 40


def best_of(runs: int, action: Callable[[], object]) -> float:
    """Return the fastest of several timed runs, in seconds."""
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        action()
        timings.append(time.perf_counter() - started)
    return min(timings)


@pytest.fixture(scope="module")
def large_table() -> tuple[HandleTable, bytes]:
    """A two-million-handle table where one in a hundred handles is a file."""
    table = HandleTable()
    entries = (
        HandleEntry(
            i * 16, 1000 + i % 500, i * 4, 0x120089, FILE_TYPE if i % 100 == 0 else 7
        )
        for i in range(LARGE_TABLE)
    )
    return table, table.encode(entries)


@pytest.fixture(scope="module")
def engine() -> Engine:
    """The real engine, created once."""
    return Engine.create()


class TestCoreBudgets:
    """Pure-Python hot paths."""

    def test_select_file_handles_from_two_million(
        self, large_table: tuple[HandleTable, bytes]
    ) -> None:
        """Selecting file handles from 2 M entries takes under 0.6 s."""
        table, buffer = large_table

        elapsed = best_of(3, lambda: table.select(buffer, FILE_TYPE))

        assert elapsed < 0.6, f"select took {elapsed:.3f} s"

    def test_find_probe_in_two_million(
        self, large_table: tuple[HandleTable, bytes]
    ) -> None:
        """Finding the probe handle's type takes under 0.3 s."""
        table, buffer = large_table

        elapsed = best_of(3, lambda: table.type_index_of(buffer, 1499, 3996))

        assert elapsed < 0.3, f"type_index_of took {elapsed:.3f} s"

    def test_match_two_hundred_thousand_paths(self) -> None:
        """Matching 200 k deep paths against folder targets takes under 1.5 s."""
        matcher = TargetMatcher(
            [TargetSpec.of(rf"C:\Projects\target{i}", is_dir=True) for i in range(20)]
        )
        paths = [
            rf"C:\Users\me\AppData\Local\Cache\{i}\a\b\c\file{i}.dat"
            for i in range(200_000)
        ]

        elapsed = best_of(3, lambda: [matcher.match(path) for path in paths])

        assert elapsed < 1.5, f"matching took {elapsed:.3f} s"


class TestScanBudgets:
    """Whole scans on the real machine."""

    def test_file_scan(self, engine: Engine, tmp_path: Path) -> None:
        """A scan for one held file completes in under 3 s."""
        file = tmp_path / "held.txt"
        file.write_text("x", encoding="utf-8")
        specs = TargetResolver().resolve([str(file)])

        with Holder(open_files=(file,)):
            elapsed = best_of(2, lambda: engine.finder.scan(specs))

        assert elapsed < 3.0, f"file scan took {elapsed:.3f} s"

    def test_folder_scan_with_modules(self, engine: Engine, tmp_path: Path) -> None:
        """A folder scan, which also walks every process's modules, is under 5 s."""
        specs = TargetResolver().resolve([str(tmp_path)])

        with Holder(cwd=tmp_path):
            elapsed = best_of(2, lambda: engine.finder.scan(specs))

        assert elapsed < 5.0, f"folder scan took {elapsed:.3f} s"
