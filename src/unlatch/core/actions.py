"""Verified actions that free a held path: end a process or release a handle."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol

from unlatch.core.matching import WindowsPath
from unlatch.exceptions import ActionError, StaleTargetError
from unlatch.models import Hold, HoldingProcess, HoldKind, ProcessIdentity

logger = logging.getLogger(__name__)


class ProcessControl(Protocol):
    """Inspect and terminate processes."""

    def current_identity(self, pid: int) -> ProcessIdentity | None:
        """Return the identity of the process now using ``pid``, or None."""
        ...

    def terminate(self, pid: int) -> None:
        """Terminate a process and wait briefly for it to exit."""
        ...


class HandleControl(Protocol):
    """Inspect and close handles in other processes."""

    def resolve(self, pid: int, handle: int) -> str | None:
        """Return the path a handle names now, or None if it names no file."""
        ...

    def close(self, pid: int, handle: int) -> None:
        """Close a handle inside another process."""
        ...


@dataclass(slots=True)
class ActionSummary:
    """Outcome of an action applied to several processes."""

    succeeded: list[HoldingProcess] = field(default_factory=list)
    failed: list[tuple[HoldingProcess, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when every action succeeded."""
        return not self.failed


class LockActions:
    """End processes and release handles, refusing anything that changed."""

    def __init__(self, processes: ProcessControl, handles: HandleControl) -> None:
        self._processes = processes
        self._handles = handles

    def end_process(self, process: HoldingProcess) -> None:
        """Terminate the process, if it is still the one that was scanned.

        Raises:
            StaleTargetError: The process exited or its PID was reused.
            ActionError: Windows refused to terminate it.
        """
        self._verify(process.identity)
        logger.info("Ending process %s (PID %d)", process.name, process.pid)
        self._processes.terminate(process.pid)

    def end_all(self, processes: Iterable[HoldingProcess]) -> ActionSummary:
        """End every process, collecting failures instead of stopping."""
        summary = ActionSummary()
        for process in processes:
            try:
                self.end_process(process)
            except ActionError as err:
                summary.failed.append((process, str(err)))
            else:
                summary.succeeded.append(process)
        return summary

    def release(self, process: HoldingProcess, hold: Hold) -> None:
        """Close one open handle, if it still names the scanned path.

        Raises:
            ActionError: The hold is not a handle, or Windows refused.
            StaleTargetError: The process or the handle changed since the scan.
        """
        if hold.kind is not HoldKind.HANDLE or hold.handle is None:
            raise ActionError(f"Only open handles can be released: {hold.path}")
        self._verify(process.identity)
        current = self._handles.resolve(process.pid, hold.handle)
        if current is None or WindowsPath.key(current) != WindowsPath.key(hold.path):
            raise StaleTargetError(
                f"Handle {hold.handle:#x} in {process.name} no longer names "
                f"{hold.path}; refresh and try again"
            )
        logger.info(
            "Releasing handle %#x on %s in %s (PID %d)",
            hold.handle,
            hold.path,
            process.name,
            process.pid,
        )
        self._handles.close(process.pid, hold.handle)

    def release_all(self, process: HoldingProcess) -> ActionSummary:
        """Release every handle the process holds on the targets."""
        summary = ActionSummary()
        errors = []
        for hold in process.handle_holds:
            try:
                self.release(process, hold)
            except ActionError as err:
                errors.append(str(err))
        if errors:
            summary.failed.append((process, "; ".join(errors)))
        else:
            summary.succeeded.append(process)
        return summary

    def _verify(self, scanned: ProcessIdentity) -> None:
        """Refuse to act when the PID now belongs to a different process."""
        current = self._processes.current_identity(scanned.pid)
        if current is None:
            raise StaleTargetError(
                f"{scanned.name} (PID {scanned.pid}) is no longer running"
            )
        same_name = current.name.casefold() == scanned.name.casefold()
        same_start = scanned.created is None or current.created == scanned.created
        if not (same_name and same_start):
            raise StaleTargetError(
                f"PID {scanned.pid} now belongs to a different process "
                f"({current.name}); refresh and try again"
            )
