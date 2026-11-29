"""Find, resolve, and close file handles held by other processes."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import msvcrt
import os
import sys
import time
from collections import defaultdict
from dataclasses import dataclass

from unlatch.core.devices import DevicePathMap
from unlatch.core.finder import SourceResult
from unlatch.core.handle_table import HandleEntry, HandleTable
from unlatch.core.matching import TargetMatcher, WindowsPath
from unlatch.core.watchdog import StallGuard
from unlatch.exceptions import ActionError, PlatformError
from unlatch.models import Hold, HoldKind
from unlatch.native.devices import DeviceMounts
from unlatch.native.win32 import (
    DUPLICATE_CLOSE_SOURCE,
    DUPLICATE_SAME_ACCESS,
    FILE_NAME_NORMALIZED,
    FILE_TYPE_DISK,
    MAX_LONG_PATH,
    OBJECT_NAME_INFORMATION,
    POINTER_SIZE,
    PROCESS_DUP_HANDLE,
    STATUS_INFO_LENGTH_MISMATCH,
    STATUS_SUCCESS,
    SYSTEM_EXTENDED_HANDLE_INFORMATION,
    VOLUME_NAME_DOS,
    OwnedHandle,
    ThreadBuffer,
    Win32,
)

logger = logging.getLogger(__name__)

_INITIAL_BUFFER = 4 * 1024 * 1024
_MAX_BUFFER = 1024 * 1024 * 1024
_UNOPENABLE_PIDS = frozenset({0, 4})  # Idle and System
STALL_MEMORY_SECONDS = 120.0

type StallKey = tuple[int, int, int]


class HandleNames:
    """Resolve the path a handle in another process refers to.

    The fast path reads the kernel object name (``NtQueryObject``) and
    translates its device prefix with a :class:`DevicePathMap`; this also names
    files on volumes mounted in folders. ``GetFinalPathNameByHandleW`` is the
    fallback for unknown devices and for names that may hold 8.3 short
    components, which only it expands.
    """

    def __init__(self, devices: DevicePathMap | None = None) -> None:
        self._local = ThreadBuffer()
        self._current = Win32.GetCurrentProcess()
        self._devices = devices

    def resolve_in(self, process: int, handle: int) -> str | None:
        """Duplicate ``handle`` out of an open process and return its disk path."""
        duplicate = ctypes.wintypes.HANDLE()
        if not Win32.DuplicateHandle(
            process,
            handle,
            self._current,
            ctypes.byref(duplicate),
            0,
            False,  # noqa: FBT003 - Win32 BOOL
            DUPLICATE_SAME_ACCESS,
        ):
            return None
        with OwnedHandle(duplicate.value) as owned:
            # Only disk files: asking a pipe for its name can block forever
            if Win32.GetFileType(owned.value) != FILE_TYPE_DISK:
                return None
            fast = self._mapped_name(owned.value)
            if fast is not None:
                return fast
            return self._final_name(owned.value)

    def _mapped_name(self, handle: int) -> str | None:
        """Kernel object name translated through the device map, if usable."""
        if self._devices is None:
            return None
        name = self._object_name(handle)
        if name is None:
            return None
        path = self._devices.to_dos(name)
        if path is None or "~" in path:
            return None
        return WindowsPath.display(path)

    def _object_name(self, handle: int) -> str | None:
        r"""The kernel name of the object, such as ``\Device\HarddiskVolume3\x``."""
        buffer = self._local.object_buffer
        needed = ctypes.wintypes.ULONG()
        status = Win32.NtQueryObject(
            handle,
            OBJECT_NAME_INFORMATION,
            buffer,
            ctypes.sizeof(buffer),
            ctypes.byref(needed),
        )
        if status != STATUS_SUCCESS:
            return None
        # UNICODE_STRING: USHORT Length (bytes), USHORT MaximumLength, PWSTR Buffer
        length = ctypes.c_ushort.from_buffer(buffer, 0).value
        address = ctypes.c_void_p.from_buffer(buffer, POINTER_SIZE).value
        if not length or address is None or address == 0:
            return None
        return ctypes.wstring_at(address, length // 2)

    def _final_name(self, handle: int) -> str | None:
        """The normalized DOS path from the file system."""
        buffer = self._local.buffer
        length = Win32.GetFinalPathNameByHandleW(
            handle,
            buffer,
            MAX_LONG_PATH,
            FILE_NAME_NORMALIZED | VOLUME_NAME_DOS,
        )
        if not 0 < length < MAX_LONG_PATH:
            return None
        return WindowsPath.display(buffer.value[:length])


@dataclass(frozen=True, slots=True)
class _Work:
    """One handle to resolve, with the open process it belongs to."""

    process: int
    entry: HandleEntry


class SystemHandleSource:
    """Find open file and folder handles through the system handle table."""

    name = "handles"

    def __init__(self, guard: StallGuard | None = None) -> None:
        self._guard = guard or StallGuard(stall_timeout=0.2)
        self._table = HandleTable(POINTER_SIZE)
        self._buffer_size = _INITIAL_BUFFER
        # Handles whose name lookup stalled, with when: later scans within the
        # memory skip them instead of waiting out the timeout again
        self._stalled: dict[StallKey, float] = {}
        self._clock = time.monotonic

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Return every open handle on the targets."""
        result = SourceResult()
        entries = self._file_entries()
        by_pid: dict[int, list[HandleEntry]] = defaultdict(list)
        for entry in entries:
            if entry.pid not in exclude:
                by_pid[entry.pid].append(entry)
        processes: list[OwnedHandle] = []
        try:
            work, shared, skipped = self._plan(by_pid, processes, result)
            self._resolve(work, shared, matcher, result, skipped)
        finally:
            for process in processes:
                process.close()
        return result

    @staticmethod
    def stall_key(entry: HandleEntry) -> StallKey:
        """Identify a handle across scans.

        The kernel object address identifies it when Windows reveals it;
        otherwise the process, handle value, and access rights do, and the
        memory expires so a reused handle value is checked again soon.
        """
        if entry.object_address:
            return (entry.object_address, 0, 0)
        return (entry.pid, entry.handle, entry.access)

    def _plan(
        self,
        by_pid: dict[int, list[HandleEntry]],
        processes: list[OwnedHandle],
        result: SourceResult,
    ) -> tuple[list[_Work], dict[int, list[HandleEntry]], int]:
        """Open each process once; resolve each kernel object only once."""
        work: list[_Work] = []
        shared: dict[int, list[HandleEntry]] = defaultdict(list)
        skipped = 0
        now = self._clock()
        self._stalled = {
            key: seen
            for key, seen in self._stalled.items()
            if now - seen < STALL_MEMORY_SECONDS
        }
        for pid, entries in by_pid.items():
            process = OwnedHandle.open_process(pid, PROCESS_DUP_HANDLE)
            if not process:
                if pid not in _UNOPENABLE_PIDS:
                    result.inaccessible.add(pid)
                continue
            processes.append(process)
            for entry in entries:
                address = entry.object_address
                if self.stall_key(entry) in self._stalled:
                    skipped += 1
                    continue
                if address and address in shared:
                    shared[address].append(entry)
                    continue
                if address:
                    shared[address].append(entry)
                work.append(_Work(process.value, entry))
        return work, shared, skipped

    def _resolve(
        self,
        work: list[_Work],
        shared: dict[int, list[HandleEntry]],
        matcher: TargetMatcher,
        result: SourceResult,
        skipped: int,
    ) -> None:
        """Resolve names under the stall guard and record matching holds."""
        names = HandleNames(DeviceMounts.current_map())
        outcome = self._guard.run(
            work, lambda item: names.resolve_in(item.process, item.entry.handle)
        )
        now = self._clock()
        self._stalled.update(
            (self.stall_key(item.entry), now) for item in outcome.stalled
        )
        count = len(outcome.stalled) + skipped
        if count:
            result.warnings.append(
                f"{count} handle{' did' if count == 1 else 's did'} not respond "
                "and could not be checked."
            )
        for item, path in outcome.results:
            if matcher.match(path) is None:
                continue
            address = item.entry.object_address
            holders = shared.get(address, [item.entry]) if address else [item.entry]
            for entry in holders:
                result.add(
                    entry.pid,
                    Hold(path, HoldKind.HANDLE, entry.handle, entry.access),
                )

    def _file_entries(self) -> list[HandleEntry]:
        """Return the handle table entries whose object type is File."""
        with open(sys.executable, "rb") as probe:  # noqa: PTH123 - need the fd
            probe_handle = msvcrt.get_osfhandle(probe.fileno())
            table = self._query_table()
        file_type = self._table.type_index_of(table, os.getpid(), probe_handle)
        return self._table.select(table, file_type)

    def _query_table(self) -> memoryview:
        """Read the system handle table, growing the buffer until it fits."""
        size = self._buffer_size
        while size <= _MAX_BUFFER:
            buffer = ctypes.create_string_buffer(size)
            needed = ctypes.wintypes.ULONG()
            status = Win32.NtQuerySystemInformation(
                SYSTEM_EXTENDED_HANDLE_INFORMATION, buffer, size, ctypes.byref(needed)
            )
            if status == STATUS_SUCCESS:
                self._buffer_size = size
                return memoryview(buffer).cast("B")
            if status != STATUS_INFO_LENGTH_MISMATCH:
                raise PlatformError(
                    f"NtQuerySystemInformation failed with status {status:#010x}"
                )
            size = max(size * 2, int(needed.value * 1.25))
        raise PlatformError("The system handle table is too large to read")


class NativeHandleControl:
    """Resolve and close single handles in other processes."""

    def __init__(self, guard: StallGuard | None = None) -> None:
        self._guard = guard or StallGuard(stall_timeout=1.0)

    def resolve(self, pid: int, handle: int) -> str | None:
        """Return the disk path a handle names now, or None."""
        with OwnedHandle.open_process(pid, PROCESS_DUP_HANDLE) as process:
            if not process:
                return None
            names = HandleNames(DeviceMounts.current_map())
            outcome = self._guard.run(
                [handle], lambda value: names.resolve_in(process.value, value)
            )
        return outcome.results[0][1] if outcome.results else None

    def close(self, pid: int, handle: int) -> None:
        """Close ``handle`` inside process ``pid``.

        Raises:
            ActionError: The process cannot be opened or the handle not closed.
        """
        with OwnedHandle.open_process(pid, PROCESS_DUP_HANDLE) as process:
            if not process:
                raise ActionError(
                    f"Access denied to PID {pid}; restart Unlatch as administrator"
                )
            if not Win32.DuplicateHandle(
                process.value,
                handle,
                None,
                None,
                0,
                False,  # noqa: FBT003 - Win32 BOOL
                DUPLICATE_CLOSE_SOURCE,
            ):
                error = Win32.last_error(f"Closing handle {handle:#x} in PID {pid}")
                raise ActionError(str(error)) from error
