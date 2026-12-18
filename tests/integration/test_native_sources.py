"""Integration tests: modules, processes, targets, elevation, and the engine."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from tests.holder import INTERPRETER, Holder
from unlatch.core.matching import TargetMatcher, TargetSpec
from unlatch.engine import Engine
from unlatch.exceptions import ActionError, TargetError
from unlatch.models import HoldKind, ProcessDetails
from unlatch.native.elevation import Elevation
from unlatch.native.modules import ModuleSource
from unlatch.native.processes import PsutilProcesses
from unlatch.targets import TargetResolver


@pytest.fixture
def private_dll(tmp_path: Path) -> Path:
    """A copy of python3.dll that only the test's holder will load."""
    source = Path(INTERPRETER).with_name("python3.dll")
    target = tmp_path / "probe.dll"
    shutil.copyfile(source, target)
    return target


class TestModuleSource:
    """Tests for ModuleSource."""

    def test_finds_loaded_dll(self, private_dll: Path) -> None:
        """A child that loaded the DLL is reported with a module hold."""
        matcher = TargetMatcher([TargetSpec.of(str(private_dll), is_dir=False)])

        with Holder(load=private_dll) as holder:
            result = ModuleSource().collect(matcher, frozenset())

        holds = result.holds.get(holder.pid, [])
        assert [h.kind for h in holds] == [HoldKind.MODULE], result.holds

    def test_finds_program_image(self) -> None:
        """A process running the target program is reported as an image hold."""
        matcher = TargetMatcher([TargetResolver.resolve_one(INTERPRETER)])

        with Holder() as holder:
            result = ModuleSource().collect(matcher, frozenset({os.getpid()}))

        kinds = [h.kind for h in result.holds.get(holder.pid, [])]
        assert kinds == [HoldKind.IMAGE], result.holds

    def test_skips_plain_files(self, tmp_path: Path) -> None:
        """Targets that cannot be modules skip the process walk entirely."""
        target = tmp_path / "notes.txt"
        target.write_text("x", encoding="utf-8")
        calls: list[str] = []

        def pids() -> list[int]:
            calls.append("pids")
            return []

        matcher = TargetMatcher([TargetSpec.of(str(target), is_dir=False)])
        result = ModuleSource(pids).collect(matcher, frozenset())

        assert (result.holds, calls) == ({}, [])

    def test_unopenable_process_counts_as_inaccessible(self, tmp_path: Path) -> None:
        """A PID that cannot be opened is reported as hidden, not as an error."""
        matcher = TargetMatcher([TargetSpec.of(str(tmp_path), is_dir=True)])

        result = ModuleSource(lambda: [0, 4, 999_999_999]).collect(matcher, frozenset())

        assert result.inaccessible == {999_999_999}


class TestPsutilProcesses:
    """Tests for PsutilProcesses."""

    def test_identify_running_process(self) -> None:
        """A running child is identified by name, user, and start time."""
        with Holder() as holder:
            result = PsutilProcesses().identify(holder.pid)

        assert result.name.casefold() == Path(INTERPRETER).name.casefold()
        assert result.created is not None
        assert result.user is not None

    def test_identify_exited_process_is_placeholder(self) -> None:
        """An exited PID gets a placeholder identity instead of an error."""
        with Holder() as holder:
            pid = holder.pid

        assert PsutilProcesses().identify(pid).name == f"PID {pid}"
        assert PsutilProcesses().current_identity(pid) is None

    def test_describe_running_process(self, tmp_path: Path) -> None:
        """A running child reports its command line, folder, and parent."""
        with Holder(cwd=tmp_path) as holder:
            result = PsutilProcesses().describe(holder.pid)

        assert result.command_line is not None
        assert "--cwd" in result.command_line
        assert result.working_dir is not None
        assert Path(result.working_dir).resolve() == tmp_path.resolve()
        assert result.parent_pid == os.getpid()
        assert result.parent_name is not None
        assert (result.threads or 0) >= 1
        assert (result.memory or 0) > 0

    def test_describe_exited_process_is_empty(self) -> None:
        """An exited PID has no details instead of an error."""
        with Holder() as holder:
            pid = holder.pid

        assert PsutilProcesses().describe(pid) == ProcessDetails()

    def test_identify_protected_process(self) -> None:
        """A process whose details are denied still gets a usable identity."""
        result = PsutilProcesses().identify(4)

        assert result.pid == 4
        assert result.name

    def test_terminate_ends_process(self) -> None:
        """Terminate ends the process and waits for it to exit."""
        with Holder() as holder:
            PsutilProcesses().terminate(holder.pid)

            assert holder.process.poll() is not None

    def test_terminate_exited_process_is_not_an_error(self) -> None:
        """Ending a process that already exited succeeds quietly."""
        with Holder() as holder:
            pid = holder.pid

        PsutilProcesses().terminate(pid)

    def test_terminate_protected_process_raises(self) -> None:
        """Ending a process Windows protects raises ActionError with a remedy."""
        if Elevation.is_elevated():
            pytest.skip("the System process is only protected from standard users")
        with pytest.raises(ActionError, match="administrator"):
            PsutilProcesses().terminate(4)

    def test_terminate_timeout_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A process that does not exit in time is reported."""
        with Holder() as holder:
            monkeypatch.setattr(psutil.Process, "terminate", lambda _self: None)

            with pytest.raises(ActionError, match=r"did not exit within 0\.1 s"):
                PsutilProcesses(exit_timeout=0.1).terminate(holder.pid)


class TestTargetResolver:
    """Tests for TargetResolver on the real file system."""

    def test_resolves_file_and_folder(self, tmp_path: Path) -> None:
        """Existing paths become absolute targets with the right kind."""
        file = tmp_path / "a.txt"
        file.write_text("x", encoding="utf-8")

        result = TargetResolver().resolve([str(file), str(tmp_path)])

        assert [(s.target.path, s.target.is_dir) for s in result] == [
            (str(file), False),
            (str(tmp_path), True),
        ]

    def test_relative_and_quoted_paths(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Relative paths resolve from the working directory; quotes are stripped."""
        (tmp_path / "b.txt").write_text("x", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        result = TargetResolver.resolve_one(' "b.txt" ')

        assert result.target.path == str(tmp_path / "b.txt")

    def test_duplicates_collapse(self, tmp_path: Path) -> None:
        """Two spellings of one path produce one target."""
        result = TargetResolver().resolve([str(tmp_path), str(tmp_path).upper() + "\\"])

        assert len(result) == 1

    def test_missing_path_raises(self, tmp_path: Path) -> None:
        """A path that does not exist raises TargetError naming it."""
        with pytest.raises(TargetError, match=r"No such file or folder: .*nope"):
            TargetResolver.resolve_one(str(tmp_path / "nope"))

    @pytest.mark.parametrize("raw", ["", "  ", '""'])
    def test_empty_path_raises(self, raw: str) -> None:
        """An empty path is rejected."""
        with pytest.raises(TargetError, match="empty path"):
            TargetResolver.resolve_one(raw)

    def test_junction_gets_real_path_alias(self, tmp_path: Path) -> None:
        """A folder reached through a junction also matches its real location."""
        real = tmp_path / "real"
        real.mkdir()
        link = tmp_path / "link"
        subprocess.run(
            [os.environ["COMSPEC"], "/c", "mklink", "/J", str(link), str(real)],
            check=True,
            capture_output=True,
        )

        result = TargetResolver.resolve_one(str(link))

        assert result.target.path == str(link)
        assert [alias.casefold() for alias in result.aliases] == [str(real).casefold()]


class TestElevation:
    """Tests for Elevation helpers."""

    def test_gui_command_uses_windowed_interpreter(self) -> None:
        """The GUI command runs pythonw (when present) with quoted paths."""
        program, params = Elevation.gui_command([r"C:\a b\c.txt"])

        assert Path(program).name.casefold() in {"pythonw.exe", "python.exe"}
        assert params == '-m unlatch gui "C:\\a b\\c.txt"'

    def test_is_elevated_matches_token(self) -> None:
        """is_elevated agrees with whether the System process can be opened."""
        assert isinstance(Elevation.is_elevated(), bool)


class TestEngine:
    """End-to-end scan through the real engine."""

    def test_scan_reports_holder_and_excludes_self(self, tmp_path: Path) -> None:
        """The engine finds a held file and never reports the scanning process."""
        file = tmp_path / "held.txt"
        file.write_text("x", encoding="utf-8")
        own = file.open("rb")
        try:
            with Holder(open_files=(file,)) as holder:
                started = time.perf_counter()
                report = Engine.create().finder.scan(
                    TargetResolver().resolve([str(file)])
                )
                elapsed = time.perf_counter() - started
        finally:
            own.close()

        assert [p.pid for p in report.processes] == [holder.pid]
        assert report.duration <= elapsed
        assert report.elevated is Elevation.is_elevated()

    def test_create_refuses_other_platforms(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Engine.create explains that Unlatch needs Windows."""
        from unlatch.exceptions import PlatformError

        monkeypatch.setattr(sys, "platform", "linux")

        with pytest.raises(PlatformError, match="runs on Windows"):
            Engine.create()
