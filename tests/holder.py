"""A child process that holds files, a working directory, or a DLL on demand."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import TracebackType

# The child runs the base interpreter directly: a venv's python.exe is a
# launcher that starts the real interpreter as a second process, so the PID
# Popen returns would not be the one holding the files.
INTERPRETER = getattr(sys, "_base_executable", sys.executable)

CHILD = """
import ctypes, os, sys
args = sys.argv[1:]
held = []
while args:
    flag, value = args.pop(0), args.pop(0)
    if flag == "--open":
        held.append(open(value, "rb"))
    elif flag == "--cwd":
        os.chdir(value)
    elif flag == "--load":
        held.append(ctypes.WinDLL(value))
sys.stdout.write("ready" + chr(10))
sys.stdout.flush()
sys.stdin.read()
"""


class Holder:
    """Context manager running a child that holds the given paths."""

    def __init__(
        self,
        *,
        open_files: tuple[Path, ...] = (),
        cwd: Path | None = None,
        load: Path | None = None,
    ) -> None:
        args: list[str] = []
        for path in open_files:
            args += ["--open", str(path)]
        if cwd is not None:
            args += ["--cwd", str(cwd)]
        if load is not None:
            args += ["--load", str(load)]
        self._args = args
        self._process: subprocess.Popen[str] | None = None

    @property
    def pid(self) -> int:
        """PID of the holding process."""
        if self._process is None:
            raise RuntimeError("Holder is not running")
        return self._process.pid

    @property
    def process(self) -> subprocess.Popen[str]:
        """The running child."""
        if self._process is None:
            raise RuntimeError("Holder is not running")
        return self._process

    def __enter__(self) -> Holder:
        """Start the child and wait until it holds everything."""
        self._process = subprocess.Popen(
            [INTERPRETER, "-I", "-c", CHILD, *self._args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        stdout = self._process.stdout
        line = stdout.readline() if stdout is not None else ""
        if line.strip() != "ready":
            self.__exit__(None, None, None)
            raise RuntimeError(f"Holder failed to start: {line!r}")
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Stop the child if it is still running."""
        process = self._process
        if process is None:
            return
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                stream.close()
