"""Tests for the verified end-process and release-handle actions."""

from __future__ import annotations

import pytest

from tests.builders import FILE, FakeHandles, FakeProcesses, holding, identity
from unlatch.core.actions import LockActions
from unlatch.exceptions import ActionError, StaleTargetError
from unlatch.models import Hold, HoldKind


def make_actions(
    processes: FakeProcesses | None = None, handles: FakeHandles | None = None
) -> tuple[LockActions, FakeProcesses, FakeHandles]:
    """Actions over fakes where PID 100 (app.exe) is running."""
    processes = processes or FakeProcesses.of([identity(100)])
    handles = handles or FakeHandles({(100, 0x40): FILE})
    return LockActions(processes, handles), processes, handles


class TestEndProcess:
    """Tests for LockActions.end_process."""

    def test_terminates_the_scanned_process(self) -> None:
        """A process that is still the scanned one is terminated."""
        actions, processes, _ = make_actions()

        actions.end_process(holding())

        assert processes.terminated == [100]

    def test_refuses_when_process_exited(self) -> None:
        """An exited process raises StaleTargetError and nothing is terminated."""
        actions, processes, _ = make_actions(FakeProcesses())

        with pytest.raises(StaleTargetError, match=r"app.exe \(PID 100\) is no longer"):
            actions.end_process(holding())

        assert processes.terminated == []

    def test_refuses_when_pid_reused_by_other_program(self) -> None:
        """A PID now used by another program is refused."""
        actions, processes, _ = make_actions(
            FakeProcesses.of([identity(100, "other.exe")])
        )

        with pytest.raises(StaleTargetError, match=r"different process \(other.exe\)"):
            actions.end_process(holding())

        assert processes.terminated == []

    def test_refuses_when_same_name_started_later(self) -> None:
        """A new instance of the same program (new start time) is refused."""
        actions, processes, _ = make_actions(
            FakeProcesses.of([identity(100, created=2000.0)])
        )

        with pytest.raises(StaleTargetError):
            actions.end_process(holding())

        assert processes.terminated == []

    def test_name_comparison_ignores_case(self) -> None:
        """Windows process names compare case-insensitively."""
        actions, processes, _ = make_actions(
            FakeProcesses.of([identity(100, "APP.EXE")])
        )

        actions.end_process(holding())

        assert processes.terminated == [100]

    def test_unknown_start_time_skips_time_check(self) -> None:
        """When the scan could not read the start time, the name check suffices."""
        actions, processes, _ = make_actions()

        actions.end_process(holding(created=None))

        assert processes.terminated == [100]

    def test_platform_refusal_propagates(self) -> None:
        """A refusal from Windows surfaces as ActionError."""
        actions, _, _ = make_actions(FakeProcesses({100: identity(100)}, refuse={100}))

        with pytest.raises(ActionError, match="Access denied ending PID 100"):
            actions.end_process(holding())


class TestEndAll:
    """Tests for LockActions.end_all."""

    def test_collects_successes_and_failures(self) -> None:
        """Every process is attempted; failures carry their reason."""
        processes = FakeProcesses.of([identity(100), identity(200)])
        processes.refuse = {200}
        actions, _, _ = make_actions(processes)
        first, second = holding(100), holding(200)

        summary = actions.end_all([first, second])

        assert summary.succeeded == [first]
        assert summary.failed == [(second, "Access denied ending PID 200")]
        assert summary.ok is False

    def test_empty_is_ok(self) -> None:
        """Ending nothing succeeds."""
        actions, _, _ = make_actions()

        assert actions.end_all([]).ok is True


class TestRelease:
    """Tests for LockActions.release."""

    def test_closes_handle_that_still_names_the_path(self) -> None:
        """A handle that still names the scanned path is closed."""
        actions, _, handles = make_actions()
        process = holding()

        actions.release(process, process.holds[0])

        assert handles.closed == [(100, 0x40)]

    def test_path_comparison_ignores_spelling(self) -> None:
        """Case and extended prefixes do not make a handle look different."""
        handles = FakeHandles({(100, 0x40): "\\\\?\\" + FILE.upper()})
        actions, _, _ = make_actions(handles=handles)
        process = holding()

        actions.release(process, process.holds[0])

        assert handles.closed == [(100, 0x40)]

    @pytest.mark.parametrize(
        "current", [None, r"C:\elsewhere.txt"], ids=["closed", "reused"]
    )
    def test_refuses_when_handle_changed(self, current: str | None) -> None:
        """A handle that was closed or now names another file is refused."""
        names = {} if current is None else {(100, 0x40): current}
        actions, _, handles = make_actions(handles=FakeHandles(names))
        process = holding()

        with pytest.raises(StaleTargetError, match=r"Handle 0x40 in app.exe"):
            actions.release(process, process.holds[0])

        assert handles.closed == []

    @pytest.mark.parametrize(
        "hold",
        [Hold(FILE, HoldKind.MODULE), Hold(FILE, HoldKind.IMAGE)],
        ids=["module", "image"],
    )
    def test_refuses_non_handle_holds(self, hold: Hold) -> None:
        """Modules and images cannot be released."""
        actions, _, handles = make_actions()

        with pytest.raises(ActionError, match="Only open handles can be released"):
            actions.release(holding(holds=[hold]), hold)

        assert handles.closed == []

    def test_refuses_handle_hold_without_value(self) -> None:
        """A handle hold with no handle value cannot be released."""
        hold = Hold(FILE, HoldKind.HANDLE, None)
        actions, _, _ = make_actions()

        with pytest.raises(ActionError, match="Only open handles"):
            actions.release(holding(holds=[hold]), hold)

    def test_refuses_when_process_changed(self) -> None:
        """The process identity is verified before the handle."""
        actions, _, handles = make_actions(FakeProcesses())
        process = holding()

        with pytest.raises(StaleTargetError, match="no longer running"):
            actions.release(process, process.holds[0])

        assert handles.closed == []


class TestReleaseAll:
    """Tests for LockActions.release_all."""

    def test_releases_every_handle_hold(self) -> None:
        """All handle holds are closed and module holds are skipped."""
        holds = [
            Hold(FILE, HoldKind.HANDLE, 0x40),
            Hold(FILE, HoldKind.HANDLE, 0x44),
            Hold(FILE, HoldKind.MODULE),
        ]
        handles = FakeHandles({(100, 0x40): FILE, (100, 0x44): FILE})
        actions, _, _ = make_actions(handles=handles)
        process = holding(holds=holds)

        summary = actions.release_all(process)

        assert summary.succeeded == [process]
        assert handles.closed == [(100, 0x40), (100, 0x44)]

    def test_reports_all_failures_together(self) -> None:
        """Failures are joined into one reason for the process."""
        holds = [Hold(FILE, HoldKind.HANDLE, 0x40), Hold(FILE, HoldKind.HANDLE, 0x44)]
        actions, _, _ = make_actions(handles=FakeHandles())
        process = holding(holds=holds)

        summary = actions.release_all(process)

        assert summary.succeeded == []
        assert len(summary.failed) == 1
        reason = summary.failed[0][1]
        assert reason.startswith("Handle 0x40 in app.exe"), reason
        assert "; Handle 0x44 in app.exe" in reason, reason
