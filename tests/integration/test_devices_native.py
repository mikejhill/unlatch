"""Integration tests: device enumeration and the fast handle-name path."""

from __future__ import annotations

import ctypes
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import override

from tests.holder import Holder
from unlatch.core.handle_table import HandleEntry
from unlatch.core.matching import TargetMatcher, TargetSpec, WindowsPath
from unlatch.core.watchdog import BatchOutcome, StallGuard
from unlatch.native.devices import DeviceMounts
from unlatch.native.handles import HandleNames, StallKey, SystemHandleSource
from unlatch.native.win32 import PROCESS_DUP_HANDLE, OwnedHandle


class TestDeviceMounts:
    """Tests for DeviceMounts on this machine."""

    def test_system_drive_maps_to_its_letter(self) -> None:
        """The system drive's device translates back to the drive root."""
        drive = os.environ["SYSTEMDRIVE"]
        device = DeviceMounts().device_of(drive)
        assert device is not None

        result = DeviceMounts.current_map().to_dos(device + r"\Windows")

        assert device.startswith("\\Device\\")
        assert result == drive + "\\Windows"

    def test_every_volume_has_mount_paths(self) -> None:
        """Listed volumes always carry at least one mount path."""
        volumes = DeviceMounts().volumes()

        assert volumes
        assert all(paths for _, paths in volumes)

    def test_unknown_dos_name_is_none(self) -> None:
        """A drive letter that does not exist has no device."""
        mounts = DeviceMounts()
        unused = next(
            f"{letter}:"
            for letter in "QRSTUVWXYJK"
            if mounts.device_of(f"{letter}:") is None
        )

        assert mounts.device_of(unused) is None


class TestHandleNames:
    """The kernel-name fast path agrees with GetFinalPathNameByHandle."""

    def test_fast_and_final_names_agree(self, tmp_path: Path) -> None:
        """Both resolution paths name a held file identically."""
        file = tmp_path / "same.txt"
        file.write_text("x", encoding="utf-8")
        matcher = TargetMatcher([TargetSpec.of(str(file), is_dir=False)])
        with Holder(open_files=(file,)) as holder:
            found = SystemHandleSource().collect(matcher, frozenset())
            handle = found.holds[holder.pid][0].handle
            assert handle is not None
            with OwnedHandle.open_process(holder.pid, PROCESS_DUP_HANDLE) as process:
                fast = HandleNames(DeviceMounts.current_map()).resolve_in(
                    process.value, handle
                )
                final = HandleNames().resolve_in(process.value, handle)

        assert fast is not None
        assert final is not None
        assert (
            WindowsPath.key(fast)
            == WindowsPath.key(final)
            == WindowsPath.key(str(file))
        )

    def test_short_names_fall_back_to_the_final_path(self, tmp_path: Path) -> None:
        """A file opened through an 8.3 short name still reports its long name."""
        folder = tmp_path / "a long folder name"
        folder.mkdir()
        file = folder / "held.txt"
        file.write_text("x", encoding="utf-8")
        short = Paths.short(file)
        matcher = TargetMatcher([TargetSpec.of(str(file), is_dir=False)])

        with Holder(open_files=(Path(short),)) as holder:
            found = SystemHandleSource().collect(matcher, frozenset())

        assert holder.pid in found.holds, f"opened as {short}"


class StallEverything(StallGuard):
    """A guard that reports every item as stalled and keeps each batch."""

    def __init__(self) -> None:
        super().__init__()
        self.batches: list[list[object]] = []

    @override
    def run[T, R](
        self, items: Sequence[T], call: Callable[[T], R | None]
    ) -> BatchOutcome[T, R]:
        """Stall on everything without calling ``call``."""
        del call
        self.batches.append(list(items))
        return BatchOutcome(stalled=list(items))


class TestStallMemory:
    """A handle that stalled once is skipped on later scans."""

    def test_stalled_objects_are_skipped_next_time(self, tmp_path: Path) -> None:
        """After a stall, the same kernel objects are not resolved again."""
        file = tmp_path / "slow.txt"
        file.write_text("x", encoding="utf-8")
        matcher = TargetMatcher([TargetSpec.of(str(file), is_dir=False)])
        guard = StallEverything()
        source = SystemHandleSource(guard)

        with Holder(open_files=(file,)):
            first = source.collect(matcher, frozenset())
            second = source.collect(matcher, frozenset())

        first_keys = Batches.keys(guard.batches[0])
        second_keys = Batches.keys(guard.batches[1])
        assert first_keys, "the first scan tried to resolve handles"
        assert not first_keys & second_keys, "stalled handles were retried"
        assert first.warnings
        assert second.warnings, "skipped handles are still reported as unchecked"


class Batches:
    """Helpers for inspecting guarded batches."""

    @staticmethod
    def keys(items: list[object]) -> set[StallKey]:
        """Stall-memory keys of the handles in a batch."""
        return {
            SystemHandleSource.stall_key(entry)
            for entry in (getattr(item, "entry", None) for item in items)
            if isinstance(entry, HandleEntry)
        }


class Paths:
    """Path helpers for these tests."""

    @staticmethod
    def short(path: Path) -> str:
        """The 8.3 spelling of ``path`` (or the long one if 8.3 names are off)."""
        buffer = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 1024)
        return str(buffer.value[:length]) if length else str(path)
