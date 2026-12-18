"""Builders and fakes shared by the test suites."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from unlatch.core.finder import SourceResult
from unlatch.core.matching import TargetMatcher, TargetSpec
from unlatch.exceptions import ActionError
from unlatch.models import (
    Hold,
    HoldingProcess,
    HoldKind,
    ProcessDetails,
    ProcessIdentity,
    ScanReport,
    Target,
)

FILE = r"C:\work\report.docx"
FOLDER = r"C:\work"


def identity(
    pid: int = 100,
    name: str = "app.exe",
    *,
    user: str | None = r"PC\me",
    created: float | None = 1000.0,
    exe: str | None = r"C:\Program Files\App\app.exe",
) -> ProcessIdentity:
    """A process identity with valid defaults."""
    return ProcessIdentity(pid, name, exe, user, created)


def holding(
    pid: int = 100,
    name: str = "app.exe",
    holds: Sequence[Hold] | None = None,
    *,
    user: str | None = r"PC\me",
    created: float | None = 1000.0,
) -> HoldingProcess:
    """A process holding the default file through one handle."""
    chosen = tuple(holds) if holds is not None else (Hold(FILE, HoldKind.HANDLE, 0x40),)
    return HoldingProcess(identity(pid, name, user=user, created=created), chosen)


def report(  # noqa: PLR0913 - builder with keyword overrides
    processes: Sequence[HoldingProcess] = (),
    *,
    targets: Sequence[Target] = (Target(FILE, is_dir=False),),
    elevated: bool = False,
    inaccessible: int = 0,
    duration: float = 0.25,
    warnings: Sequence[str] = (),
) -> ScanReport:
    """A scan report with valid defaults."""
    return ScanReport(
        tuple(targets),
        tuple(processes),
        elevated,
        inaccessible,
        duration,
        tuple(warnings),
    )


def spec(path: str = FILE, *, is_dir: bool = False) -> TargetSpec:
    """A target spec for an absolute Windows path."""
    return TargetSpec.of(path, is_dir=is_dir)


@dataclass
class FakeSource:
    """A hold source that returns fixed holds for paths the matcher accepts."""

    name: str = "fake"
    holds: dict[int, list[Hold]] = field(default_factory=dict)
    inaccessible: set[int] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    seen_exclude: frozenset[int] | None = None

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Return the configured holds that match the targets."""
        self.seen_exclude = exclude
        result = SourceResult(inaccessible=set(self.inaccessible))
        result.warnings.extend(self.warnings)
        for pid, holds in self.holds.items():
            for hold in holds:
                if matcher.match(hold.path) is not None:
                    result.add(pid, hold)
        return result


@dataclass
class FakeProcesses:
    """Process directory and control backed by a dictionary."""

    running: dict[int, ProcessIdentity] = field(default_factory=dict)
    details: dict[int, ProcessDetails] = field(default_factory=dict)
    terminated: list[int] = field(default_factory=list)
    refuse: set[int] = field(default_factory=set)

    @classmethod
    def of(cls, identities: Iterable[ProcessIdentity]) -> FakeProcesses:
        """Directory containing the given processes."""
        return cls({item.pid: item for item in identities})

    def identify(self, pid: int) -> ProcessIdentity:
        """Return the identity or a placeholder."""
        return self.running.get(pid) or ProcessIdentity(pid, f"PID {pid}")

    def describe(self, pid: int) -> ProcessDetails:
        """Return the configured details, or none known."""
        return self.details.get(pid, ProcessDetails())

    def current_identity(self, pid: int) -> ProcessIdentity | None:
        """Return the identity if running."""
        return self.running.get(pid)

    def terminate(self, pid: int) -> None:
        """Remove the process, or refuse."""
        if pid in self.refuse:
            raise ActionError(f"Access denied ending PID {pid}")
        self.terminated.append(pid)
        self.running.pop(pid, None)


@dataclass
class FakeHandles:
    """Handle control backed by a dictionary of (pid, handle) -> path."""

    names: dict[tuple[int, int], str] = field(default_factory=dict)
    closed: list[tuple[int, int]] = field(default_factory=list)
    access: dict[tuple[int, int], int] = field(default_factory=dict)
    refuse: bool = False

    def resolve(self, pid: int, handle: int) -> str | None:
        """Return the configured path."""
        return self.names.get((pid, handle))

    def close(self, pid: int, handle: int) -> None:
        """Record the close, or refuse."""
        if self.refuse:
            raise ActionError("Access denied")
        self.closed.append((pid, handle))
        self.names.pop((pid, handle), None)


@dataclass
class LiveSource:
    """Reports each still-open fake handle and each running module holder."""

    processes: FakeProcesses
    handles: FakeHandles
    modules: dict[int, str] = field(default_factory=dict)
    name: str = "live"

    def collect(self, matcher: TargetMatcher, exclude: frozenset[int]) -> SourceResult:
        """Return holds that still exist."""
        result = SourceResult()
        for (pid, handle), path in self.handles.names.items():
            alive = pid in self.processes.running and pid not in exclude
            if alive and matcher.match(path) is not None:
                granted = self.handles.access.get((pid, handle))
                result.add(pid, Hold(path, HoldKind.HANDLE, handle, granted))
        for pid, path in self.modules.items():
            if pid in self.processes.running and matcher.match(path) is not None:
                result.add(pid, Hold(path, HoldKind.MODULE))
        return result
