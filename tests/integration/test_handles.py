"""Integration tests: real handle enumeration, resolution, and closing."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.holder import Holder
from unlatch.core.matching import TargetMatcher, TargetSpec
from unlatch.exceptions import ActionError
from unlatch.models import HoldKind
from unlatch.native.handles import NativeHandleControl, SystemHandleSource


@pytest.fixture
def held_file(tmp_path: Path) -> Path:
    """A file inside a fresh folder."""
    path = tmp_path / "held.txt"
    path.write_text("data", encoding="utf-8")
    return path


def matcher_for(path: Path) -> TargetMatcher:
    """A matcher for one existing path."""
    return TargetMatcher([TargetSpec.of(str(path), is_dir=path.is_dir())])


class TestSystemHandleSource:
    """Tests for SystemHandleSource against real processes."""

    def test_finds_open_file_handle(self, held_file: Path) -> None:
        """A child that opened the file is reported with its handle value."""
        with Holder(open_files=(held_file,)) as holder:
            result = SystemHandleSource().collect(matcher_for(held_file), frozenset())

            holds = result.holds.get(holder.pid, [])
            assert [h.kind for h in holds] == [HoldKind.HANDLE], result.holds
            assert holds[0].path.casefold() == str(held_file).casefold()
            assert holds[0].handle is not None

    def test_finds_working_directory_inside_folder(self, tmp_path: Path) -> None:
        """A child whose working directory is in the folder holds the folder."""
        inner = tmp_path / "inner"
        inner.mkdir()
        with Holder(cwd=inner) as holder:
            result = SystemHandleSource().collect(matcher_for(tmp_path), frozenset())

            paths = [h.path.casefold() for h in result.holds.get(holder.pid, [])]
            assert str(inner).casefold() in paths, result.holds

    def test_excluded_process_is_skipped(self, held_file: Path) -> None:
        """An excluded PID is never inspected or reported."""
        with Holder(open_files=(held_file,)) as holder:
            result = SystemHandleSource().collect(
                matcher_for(held_file), frozenset({holder.pid})
            )

            assert holder.pid not in result.holds

    def test_unheld_file_reports_nothing(self, held_file: Path) -> None:
        """A file nobody opened has no holders."""
        result = SystemHandleSource().collect(
            matcher_for(held_file), frozenset({os.getpid()})
        )

        assert result.holds == {}


class TestNativeHandleControl:
    """Tests for NativeHandleControl."""

    def test_resolve_and_close_frees_the_file(self, held_file: Path) -> None:
        """Closing the child's handle lets the file be deleted while it runs."""
        with Holder(open_files=(held_file,)) as holder:
            found = SystemHandleSource().collect(matcher_for(held_file), frozenset())
            handle = found.holds[holder.pid][0].handle
            assert handle is not None
            control = NativeHandleControl()

            resolved = control.resolve(holder.pid, handle)
            control.close(holder.pid, handle)
            held_file.unlink()

            assert resolved is not None
            assert resolved.casefold() == str(held_file).casefold()
            assert not held_file.exists()
            assert holder.process.poll() is None, "the holder must keep running"

    def test_resolve_unknown_process_is_none(self) -> None:
        """A PID that cannot be opened resolves to None."""
        assert NativeHandleControl().resolve(0, 4) is None

    def test_resolve_invalid_handle_is_none(self) -> None:
        """A handle value that is not open resolves to None."""
        with Holder() as holder:
            assert NativeHandleControl().resolve(holder.pid, 0xFFFC) is None

    def test_close_in_unopenable_process_raises(self) -> None:
        """Closing a handle in a process that cannot be opened is refused."""
        with pytest.raises(ActionError, match="Access denied to PID 0"):
            NativeHandleControl().close(0, 4)

    def test_close_invalid_handle_raises(self) -> None:
        """Closing a handle value that is not open raises with Windows' reason."""
        with Holder() as holder, pytest.raises(ActionError, match="Closing handle"):
            NativeHandleControl().close(holder.pid, 0xFFFC)
