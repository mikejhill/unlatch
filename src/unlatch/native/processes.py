"""Process facts and termination through psutil."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable

import psutil

from unlatch.exceptions import ActionError
from unlatch.models import ProcessDetails, ProcessIdentity

logger = logging.getLogger(__name__)

_EXIT_TIMEOUT = 5.0


class PsutilProcesses:
    """Identify and terminate processes; implements both process protocols."""

    def __init__(self, exit_timeout: float = _EXIT_TIMEOUT) -> None:
        self._exit_timeout = exit_timeout

    def identify(self, pid: int) -> ProcessIdentity:
        """Return what can be learned about ``pid``; never raises."""
        return self.current_identity(pid) or ProcessIdentity(pid, f"PID {pid}")

    def current_identity(self, pid: int) -> ProcessIdentity | None:
        """Return the identity of the process using ``pid``, or None if none."""
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                name = process.name()
                created = process.create_time()
                exe = self._optional(process.exe)
                user = self._optional(process.username)
        except psutil.NoSuchProcess:
            return None
        except psutil.AccessDenied:
            return ProcessIdentity(pid, f"PID {pid}")
        return ProcessIdentity(pid, name or f"PID {pid}", exe or None, user, created)

    def describe(self, pid: int) -> ProcessDetails:
        """Return the command line, parent, and resource use of ``pid``.

        Each fact Windows refuses is left as None; this never raises.
        """
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                arguments = self._value(process.cmdline)
                working_dir = self._value(process.cwd)
                parent_pid = self._value(process.ppid)
                threads = self._value(process.num_threads)
                handles = self._value(process.num_handles)
                memory = self._value(lambda: process.memory_info().rss)
                created = self._value(process.create_time)
        except psutil.NoSuchProcess:
            return ProcessDetails()
        return ProcessDetails(
            command_line=subprocess.list2cmdline(arguments) if arguments else None,
            working_dir=working_dir or None,
            parent_pid=parent_pid or None,
            parent_name=self._parent_name(parent_pid, created),
            threads=threads,
            handles=handles,
            memory=memory,
        )

    @classmethod
    def _parent_name(cls, ppid: int | None, child_created: float | None) -> str | None:
        """Name of the parent, unless it exited and its PID was reused since."""
        if ppid is None or ppid == 0:
            return None
        try:
            parent = psutil.Process(ppid)
            with parent.oneshot():
                created = parent.create_time()
                name = parent.name()
        except (psutil.Error, OSError):
            return None
        if child_created is not None and created > child_created:
            return None  # a newer process took the PID of the exited parent
        return str(name) if name else None

    @staticmethod
    def _value[T](getter: Callable[[], T]) -> T | None:
        """Call a psutil getter, returning None when Windows refuses."""
        try:
            return getter()
        except (psutil.AccessDenied, psutil.ZombieProcess, OSError):
            return None

    def terminate(self, pid: int) -> None:
        """Terminate ``pid`` and wait for it to exit.

        Raises:
            ActionError: Access was denied or the process did not exit in time.
        """
        try:
            process = psutil.Process(pid)
            process.terminate()
            process.wait(timeout=self._exit_timeout)
        except psutil.NoSuchProcess:
            logger.debug("PID %d had already exited", pid)
        except psutil.AccessDenied as err:
            raise ActionError(
                f"Access denied ending PID {pid}; restart Unlatch as administrator"
            ) from err
        except psutil.TimeoutExpired as err:
            raise ActionError(
                f"PID {pid} did not exit within {self._exit_timeout:g} s"
            ) from err

    @staticmethod
    def _optional(getter: object) -> str | None:
        """Call a psutil getter, returning None when access is denied."""
        if not callable(getter):
            return None
        try:
            value = getter()
        except (psutil.AccessDenied, psutil.ZombieProcess):
            return None
        return str(value) if value else None
