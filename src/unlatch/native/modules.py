"""Find program images and loaded modules that hold the targets."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

import psutil

from unlatch.core.finder import SourceResult
from unlatch.core.matching import TargetMatcher, WindowsPath
from unlatch.models import Hold, HoldKind
from unlatch.native.win32 import (
    LIST_MODULES_ALL,
    MAX_LONG_PATH,
    PROCESS_QUERY_INFORMATION,
    PROCESS_QUERY_LIMITED_INFORMATION,
    PROCESS_VM_READ,
    OwnedHandle,
    ThreadBuffer,
    Win32,
)

logger = logging.getLogger(__name__)

_MODULE_SLOTS = 1024
_UNOPENABLE_PIDS = frozenset({0, 4})
_WORKERS = 4


class ModuleSource:
    """Find processes whose program file or a loaded DLL is a target."""

    name = "modules"

    def __init__(self, pids: Callable[[], Iterable[int]] = psutil.pids) -> None:
        self._pids = pids
        self._local = ThreadBuffer()

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Return image and module holds on the targets."""
        result = SourceResult()
        if not matcher.could_hold_modules():
            return result
        pids = [
            pid
            for pid in self._pids()
            if pid not in exclude and pid not in _UNOPENABLE_PIDS
        ]
        with ThreadPoolExecutor(_WORKERS, thread_name_prefix="unlatch-modules") as pool:
            found = pool.map(lambda pid: self._inspect(pid, matcher), pids)
            for pid, holds in zip(pids, found, strict=True):
                if holds is None:
                    result.inaccessible.add(pid)
                for hold in holds or ():
                    result.add(pid, hold)
        return result

    def _inspect(self, pid: int, matcher: TargetMatcher) -> list[Hold] | None:
        """Return one process's matching holds, or None if it cannot be opened."""
        image = self._image(pid)
        if image is None:
            return None
        holds = []
        if matcher.match(image) is not None:
            holds.append(Hold(image, HoldKind.IMAGE))
        # The first module is always the program itself, already listed above
        holds.extend(
            Hold(module, HoldKind.MODULE)
            for module in self._modules(pid)[1:]
            if matcher.match(module) is not None
        )
        return holds

    def _image(self, pid: int) -> str | None:
        """Return the full path of the process's program file."""
        with OwnedHandle.open_process(pid, PROCESS_QUERY_LIMITED_INFORMATION) as proc:
            if not proc:
                return None
            size = ctypes.wintypes.DWORD(MAX_LONG_PATH)
            buffer = self._local.buffer
            if not Win32.QueryFullProcessImageNameW(
                proc.value, 0, buffer, ctypes.byref(size)
            ):
                return None
            return WindowsPath.display(buffer.value[: size.value])

    def _modules(self, pid: int) -> list[str]:
        """Return the paths of every module loaded in the process."""
        access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
        with OwnedHandle.open_process(pid, access) as proc:
            if not proc:
                return []
            slots = (ctypes.wintypes.HMODULE * _MODULE_SLOTS)()
            needed = ctypes.wintypes.DWORD()
            if not Win32.EnumProcessModulesEx(
                proc.value,
                slots,
                ctypes.sizeof(slots),
                ctypes.byref(needed),
                LIST_MODULES_ALL,
            ):
                return []
            count = min(
                needed.value // ctypes.sizeof(ctypes.wintypes.HMODULE), _MODULE_SLOTS
            )
            paths = []
            buffer = self._local.buffer
            for module in slots[:count]:
                length = Win32.GetModuleFileNameExW(
                    proc.value, module, buffer, MAX_LONG_PATH
                )
                if length:
                    paths.append(WindowsPath.display(buffer.value[:length]))
            return paths
