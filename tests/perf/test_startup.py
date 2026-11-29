"""Start-up budgets: the window must appear quickly after an Explorer launch.

Most of the start is Python and Qt loading; these tests guard the part
Unlatch controls. Heavy modules stay out of the path to the first window,
and the whole launch stays within a budget several times the time measured
on a development laptop (about 0.85 s).
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

pytestmark = pytest.mark.perf

# Loaded only once the first scan starts, on its worker thread
DEFERRED = (
    "importlib.metadata",
    "importlib.resources",
    "psutil",
    "unlatch.native.handles",
    "unlatch.native.modules",
    "unlatch.native.processes",
)
WINDOW_BUDGET_S = 3.0
LAUNCH = (
    "import sys\n"
    "from unlatch.__main__ import Application\n"
    "sys.argv = ['unlatch-gui', *sys.argv[1:]]\n"
    "Application.gui_main()\n"
)


class TestStartupPath:
    """What loads before the window shows."""

    def test_window_start_defers_heavy_modules(self) -> None:
        """The modules the window needs do not pull in the scan engine."""
        probe = (
            "import json, sys\n"
            "import unlatch.__main__, unlatch.gui.app, unlatch.gui.window\n"
            f"print(json.dumps([m for m in {DEFERRED!r} if m in sys.modules]))\n"
        )

        loaded = json.loads(
            subprocess.check_output([sys.executable, "-c", probe], text=True)
        )

        assert loaded == [], f"loaded before the window: {loaded}"


@pytest.mark.skipif(sys.platform != "win32", reason="launches the real window")
class TestStartupTime:
    """Launch to visible window, through the real entry point."""

    @staticmethod
    def _visible_window(pids: set[int]) -> bool:
        """True when one of ``pids`` shows a window titled with Unlatch."""
        user32 = ctypes.WinDLL("user32")
        found: list[bool] = []
        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
        )

        def visit(hwnd: int, _extra: int) -> bool:
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd):
                title = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, title, 256)
                found.append("Unlatch" in title.value)
            return True

        user32.EnumWindows(callback_type(visit), None)
        return any(found)

    @staticmethod
    def _family(pid: int) -> set[int]:
        """The launcher and the interpreter it starts."""
        try:
            return {pid, *(c.pid for c in psutil.Process(pid).children(recursive=True))}
        except psutil.Error:
            return {pid}

    def _launch_once(self, target: Path, env: dict[str, str]) -> float:
        """Seconds from process start to a visible window."""
        windowed = Path(sys.executable).with_name("pythonw.exe")
        started = time.perf_counter()
        process = subprocess.Popen([str(windowed), "-c", LAUNCH, str(target)], env=env)
        try:
            while time.perf_counter() - started < WINDOW_BUDGET_S * 3:
                if self._visible_window(self._family(process.pid)):
                    return time.perf_counter() - started
                time.sleep(0.01)
            return float("inf")
        finally:
            for pid in self._family(process.pid):
                with contextlib.suppress(psutil.Error):
                    psutil.Process(pid).kill()
            process.wait(timeout=10)

    def test_window_appears_within_budget(self, tmp_path: Path) -> None:
        """The window shows within the budget, best of three launches."""
        target = tmp_path / "held.txt"
        target.write_text("x", encoding="utf-8")
        # A separate user name gives a separate single-instance channel, so a
        # running Unlatch does not receive these launches
        env = {**os.environ, "LOGNAME": "unlatch-startup-test"}

        best = min(self._launch_once(target, env) for _ in range(3))

        assert best < WINDOW_BUDGET_S, f"window took {best:.2f} s"
