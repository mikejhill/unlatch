"""Detect elevation and relaunch Unlatch as administrator."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from unlatch.exceptions import PlatformError
from unlatch.native.win32 import SHELL_EXECUTE_SUCCESS_MIN, SW_SHOWNORMAL, Win32


class Elevation:
    """Administrator status and elevated relaunch."""

    @staticmethod
    def is_elevated() -> bool:
        """True when this process runs with an elevated administrator token."""
        return bool(Win32.IsUserAnAdmin())

    @staticmethod
    def gui_interpreter() -> Path:
        """Return ``pythonw.exe`` beside the interpreter, or the interpreter."""
        executable = Path(sys.executable)
        windowed = executable.with_name("pythonw.exe")
        return windowed if windowed.exists() else executable

    @classmethod
    def gui_command(cls, paths: Sequence[str]) -> tuple[str, str]:
        """Return the program and parameters that open the GUI on ``paths``."""
        params = subprocess.list2cmdline(["-m", "unlatch", "gui", *paths])
        return str(cls.gui_interpreter()), params

    @classmethod
    def relaunch_elevated(cls, paths: Sequence[str]) -> None:
        """Start an elevated GUI on ``paths`` through the UAC prompt.

        Raises:
            PlatformError: The user declined the prompt or the launch failed.
        """
        program, params = cls.gui_command(paths)
        result = Win32.ShellExecuteW(
            None, "runas", program, params, None, SW_SHOWNORMAL
        )
        if (result or 0) <= SHELL_EXECUTE_SUCCESS_MIN:
            raise PlatformError("Unlatch was not restarted as administrator")
