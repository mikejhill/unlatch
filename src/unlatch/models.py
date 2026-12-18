"""Immutable result types shared by the scan engine, the CLI, and the GUI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

MENU_LABEL = "Check locks with Unlatch"


class HoldKind(StrEnum):
    """How a process holds a path."""

    HANDLE = "handle"
    MODULE = "module"
    IMAGE = "image"

    @property
    def label(self) -> str:
        """Human-readable name of the hold kind."""
        return _KIND_LABELS[self]


_KIND_LABELS = {
    HoldKind.HANDLE: "Open handle",
    HoldKind.MODULE: "Loaded module",
    HoldKind.IMAGE: "Program file",
}


@dataclass(frozen=True, slots=True)
class Target:
    """A file or folder the user asked about."""

    path: str
    is_dir: bool


@dataclass(frozen=True, slots=True, order=True)
class Hold:
    """One reason a process keeps a path busy."""

    path: str
    kind: HoldKind
    handle: int | None = None
    access: int | None = None

    @property
    def handle_text(self) -> str:
        """The handle value as Windows tools show it, such as ``0x8C4``."""
        return "" if self.handle is None else f"0x{self.handle:X}"

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation."""
        return {
            "path": self.path,
            "kind": self.kind.value,
            "handle": self.handle,
            "access": self.access,
        }


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    """Facts that identify one process instance, even if its PID is reused."""

    pid: int
    name: str
    exe: str | None = None
    user: str | None = None
    created: float | None = None


@dataclass(frozen=True, slots=True)
class ProcessDetails:
    """Descriptive facts about a process; any field is None when Windows refuses."""

    command_line: str | None = None
    working_dir: str | None = None
    parent_pid: int | None = None
    parent_name: str | None = None
    threads: int | None = None
    handles: int | None = None
    memory: int | None = None  # working set, in bytes

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation."""
        return {
            "command_line": self.command_line,
            "working_dir": self.working_dir,
            "parent_pid": self.parent_pid,
            "parent_name": self.parent_name,
            "threads": self.threads,
            "handles": self.handles,
            "memory": self.memory,
        }


@dataclass(frozen=True, slots=True)
class HoldingProcess:
    """A process together with everything it holds among the targets."""

    identity: ProcessIdentity
    holds: tuple[Hold, ...]
    details: ProcessDetails = field(default_factory=ProcessDetails)

    @property
    def pid(self) -> int:
        """Process ID."""
        return self.identity.pid

    @property
    def name(self) -> str:
        """Process name, such as ``notepad.exe``."""
        return self.identity.name

    @property
    def handle_holds(self) -> tuple[Hold, ...]:
        """Holds that are open handles, which can be released individually."""
        return tuple(hold for hold in self.holds if hold.kind is HoldKind.HANDLE)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation."""
        identity = self.identity
        return {
            "pid": identity.pid,
            "name": identity.name,
            "exe": identity.exe,
            "user": identity.user,
            "created": identity.created,
            **self.details.to_dict(),
            "holds": [hold.to_dict() for hold in self.holds],
        }


@dataclass(frozen=True, slots=True)
class ScanReport:
    """Everything one scan found, plus how complete the scan could be."""

    targets: tuple[Target, ...]
    processes: tuple[HoldingProcess, ...]
    elevated: bool
    inaccessible: int = 0
    duration: float = 0.0
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_free(self) -> bool:
        """True when no visible process holds any target."""
        return not self.processes

    @property
    def hold_count(self) -> int:
        """Total number of holds across all processes."""
        return sum(len(process.holds) for process in self.processes)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation."""
        return {
            "targets": [
                {"path": target.path, "is_dir": target.is_dir}
                for target in self.targets
            ],
            "processes": [process.to_dict() for process in self.processes],
            "elevated": self.elevated,
            "inaccessible": self.inaccessible,
            "duration": round(self.duration, 4),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True, slots=True)
class ShellStatus:
    """The state of the Explorer menu entry."""

    installed: bool
    current: bool
    stale: tuple[str, ...] = ()
