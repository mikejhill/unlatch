"""Wire the scan engine and actions to their Windows implementations."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass

from unlatch.core.actions import LockActions
from unlatch.core.finder import LockFinder
from unlatch.exceptions import PlatformError


@dataclass(frozen=True, slots=True)
class Engine:
    """The finder, the actions, and the elevation probe for this machine."""

    finder: LockFinder
    actions: LockActions
    is_elevated: Callable[[], bool]

    @staticmethod
    def require_windows() -> None:
        """Fail early, and cheaply, anywhere but Windows.

        Raises:
            PlatformError: Not running on Windows.
        """
        if sys.platform != "win32":
            raise PlatformError(
                "Unlatch inspects Windows processes and runs on Windows"
            )

    @classmethod
    def create(cls) -> Engine:
        """Build the engine for Windows.

        Raises:
            PlatformError: Not running on Windows.
        """
        cls.require_windows()
        from unlatch.native.elevation import Elevation  # noqa: PLC0415 - win32 only
        from unlatch.native.handles import (  # noqa: PLC0415
            NativeHandleControl,
            SystemHandleSource,
        )
        from unlatch.native.modules import ModuleSource  # noqa: PLC0415
        from unlatch.native.processes import PsutilProcesses  # noqa: PLC0415

        processes = PsutilProcesses()
        finder = LockFinder(
            [SystemHandleSource(), ModuleSource()],
            processes,
            elevated=Elevation.is_elevated,
            exclude=[os.getpid()],
        )
        actions = LockActions(processes, NativeHandleControl())
        return cls(finder, actions, Elevation.is_elevated)
