"""Tests for LockFinder, which combines hold sources into a report."""

from __future__ import annotations

import itertools

from tests.builders import FILE, FOLDER, FakeProcesses, FakeSource, identity, spec
from unlatch.core.finder import LockFinder, SourceResult
from unlatch.models import Hold, HoldKind, ProcessDetails, Target

HANDLE = Hold(FILE, HoldKind.HANDLE, 0x40)
MODULE = Hold(FILE, HoldKind.MODULE)


def make_finder(
    *sources: FakeSource,
    processes: FakeProcesses | None = None,
    elevated: bool = False,
    exclude: tuple[int, ...] = (),
) -> LockFinder:
    """A finder over fake sources with a fixed clock."""
    ticks = itertools.count(10.0, 0.5)
    return LockFinder(
        list(sources),
        processes or FakeProcesses.of([identity(100), identity(200, "zed.exe")]),
        elevated=lambda: elevated,
        exclude=exclude,
        clock=lambda: next(ticks),
    )


class TestSourceResult:
    """Tests for SourceResult."""

    def test_add_groups_holds_by_pid(self) -> None:
        """Holds added for one PID accumulate in order."""
        result = SourceResult()

        result.add(1, HANDLE)
        result.add(1, MODULE)
        result.add(2, HANDLE)

        assert result.holds == {1: [HANDLE, MODULE], 2: [HANDLE]}


class TestLockFinder:
    """Tests for LockFinder.scan."""

    def test_no_holds_reports_free(self) -> None:
        """With nothing holding the target, the report is free."""
        finder = make_finder(FakeSource())

        result = finder.scan([spec()])

        assert result.is_free is True
        assert result.targets == (Target(FILE, is_dir=False),)

    def test_groups_holds_from_all_sources_by_process(self) -> None:
        """Holds from different sources for one PID merge into one process."""
        finder = make_finder(
            FakeSource(holds={100: [HANDLE]}), FakeSource(holds={100: [MODULE]})
        )

        result = finder.scan([spec()])

        assert [p.pid for p in result.processes] == [100]
        assert set(result.processes[0].holds) == {HANDLE, MODULE}

    def test_duplicate_holds_are_reported_once(self) -> None:
        """The same hold from two sources appears once."""
        finder = make_finder(
            FakeSource(holds={100: [HANDLE]}), FakeSource(holds={100: [HANDLE]})
        )

        result = finder.scan([spec()])

        assert result.processes[0].holds == (HANDLE,)

    def test_processes_sorted_by_name_then_pid(self) -> None:
        """Processes are ordered case-insensitively by name, then by PID."""
        processes = FakeProcesses.of(
            [identity(3, "Beta.exe"), identity(2, "alpha.exe"), identity(1, "beta.exe")]
        )
        source = FakeSource(holds={pid: [HANDLE] for pid in (1, 2, 3)})

        result = make_finder(source, processes=processes).scan([spec()])

        assert [p.pid for p in result.processes] == [2, 1, 3]

    def test_excluded_pids_are_dropped_and_passed_to_sources(self) -> None:
        """Excluded PIDs never appear, and every source is told to skip them."""
        source = FakeSource(holds={100: [HANDLE], 200: [HANDLE]})

        result = make_finder(source, exclude=(200,)).scan([spec()])

        assert [p.pid for p in result.processes] == [100]
        assert source.seen_exclude == frozenset({200})

    def test_holds_outside_targets_are_ignored(self) -> None:
        """A source hold on another path does not make the target held."""
        source = FakeSource(holds={100: [Hold(r"D:\other.txt", HoldKind.HANDLE, 4)]})

        assert make_finder(source).scan([spec()]).is_free is True

    def test_folder_target_collects_holds_inside_it(self) -> None:
        """A folder target is held by holds on files inside it."""
        source = FakeSource(holds={100: [HANDLE]})

        result = make_finder(source).scan([spec(FOLDER, is_dir=True)])

        assert result.hold_count == 1

    def test_inaccessible_counts_unique_pids_not_already_listed(self) -> None:
        """Hidden processes are counted once, excluding listed and excluded ones."""
        first = FakeSource(holds={100: [HANDLE]}, inaccessible={100, 7, 8})
        second = FakeSource(inaccessible={8, 9, 42})

        result = make_finder(first, second, exclude=(42,)).scan([spec()])

        assert result.inaccessible == 3

    def test_warnings_are_merged_without_duplicates(self) -> None:
        """Warnings from all sources are kept once each, in order."""
        result = make_finder(
            FakeSource(warnings=["slow", "odd"]), FakeSource(warnings=["slow"])
        ).scan([spec()])

        assert result.warnings == ("slow", "odd")

    def test_reports_elevation_and_duration(self) -> None:
        """The report carries the elevation probe and the measured duration."""
        result = make_finder(FakeSource(), elevated=True).scan([spec()])

        assert result.elevated is True
        assert result.duration == 0.5

    def test_unknown_process_gets_placeholder_identity(self) -> None:
        """A PID the directory cannot identify is still listed."""
        source = FakeSource(holds={555: [HANDLE]})

        result = make_finder(source).scan([spec()])

        assert result.processes[0].name == "PID 555"

    def test_without_sources_reports_free(self) -> None:
        """A finder with no sources still produces a valid report."""
        assert make_finder().scan([spec()]).is_free is True


class TestProcessDetails:
    """The finder attaches descriptive details to each holding process."""

    def test_details_come_from_the_directory(self) -> None:
        """Each process carries what the directory describes for its PID."""
        processes = FakeProcesses.of([identity(10)])
        processes.details[10] = ProcessDetails(command_line="app.exe --x")
        source = FakeSource(holds={10: [Hold(FILE, HoldKind.HANDLE, 1)]})

        result = LockFinder([source], processes, elevated=lambda: True).scan([spec()])

        assert result.processes[0].details.command_line == "app.exe --x"
