"""Render scan reports and action results as text or JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from unlatch.core.access import FileAccess
from unlatch.core.actions import ActionSummary
from unlatch.models import Hold, HoldingProcess, HoldKind, ScanReport


class TextStyle:
    """ANSI emphasis for terminals; every method is a no-op when disabled."""

    def __init__(self, *, enabled: bool) -> None:
        self._enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        """Wrap ``text`` in an SGR code when enabled."""
        return f"\x1b[{code}m{text}\x1b[0m" if self._enabled else text

    def bold(self, text: str) -> str:
        """Bold text."""
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        """De-emphasized text."""
        return self._wrap("2", text)

    def green(self, text: str) -> str:
        """Success-colored text."""
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        """Attention-colored text."""
        return self._wrap("33", text)


class ReportFormatter:
    """Plain-text and JSON views of a scan report, shared by CLI and GUI."""

    @staticmethod
    def leaf_name(path: str) -> str:
        """The last component of a path; a drive or share root is kept whole."""
        leaf = path.rstrip("\\").rsplit("\\", 1)[-1]
        return path if not leaf or leaf.endswith(":") else leaf

    @classmethod
    def target_summary(cls, report: ScanReport, *, short: bool = False) -> str:
        """Describe the targets in a few words; ``short`` uses the last name only."""
        targets = report.targets
        if len(targets) != 1:
            return f"{len(targets)} items"
        path = targets[0].path
        return cls.leaf_name(path) if short else path

    @staticmethod
    def process_title(process: HoldingProcess) -> str:
        """One-line title for a process, such as ``app.exe (PID 42, user)``."""
        details = [f"PID {process.pid}"]
        if process.identity.user is not None:
            details.append(process.identity.user)
        return f"{process.name} ({', '.join(details)})"

    @staticmethod
    def memory_text(size: int) -> str:
        """A byte count in the units Task Manager uses, such as ``12.3 MB``."""
        value = float(size)
        for unit in ("bytes", "KB", "MB"):
            if value < 1024:  # noqa: PLR2004 - binary unit step
                return f"{size} bytes" if unit == "bytes" else f"{value:.1f} {unit}"
            value /= 1024
        return f"{value:.1f} GB"

    @classmethod
    def process_rows(cls, process: HoldingProcess) -> list[tuple[str, str]]:
        """Labeled facts about a process, leaving out the ones Windows refused."""
        identity, details = process.identity, process.details
        parent = None
        if details.parent_pid is not None:
            parent = (
                f"{details.parent_name} (PID {details.parent_pid})"
                if details.parent_name is not None
                else f"PID {details.parent_pid}"
            )
        started = (
            datetime.fromtimestamp(identity.created, UTC)
            .astimezone()
            .strftime("%Y-%m-%d %H:%M:%S")
            if identity.created is not None
            else None
        )
        rows: list[tuple[str, str | int | None]] = [
            ("Process", f"{identity.name} (PID {identity.pid})"),
            ("Program", identity.exe),
            ("Command Line", details.command_line),
            ("Working Folder", details.working_dir),
            ("User", identity.user),
            ("Parent", parent),
            ("Started", started),
            ("Threads", details.threads),
            ("Handles", details.handles),
            (
                "Memory",
                cls.memory_text(details.memory) if details.memory is not None else None,
            ),
        ]
        return [(label, str(value)) for label, value in rows if value is not None]

    @classmethod
    def process_details(cls, process: HoldingProcess) -> str:
        """Everything Unlatch knows about a process, one fact per line."""
        return "\n".join(
            f"{label}: {value}" for label, value in cls.process_rows(process)
        )

    @staticmethod
    def hold_facts(hold: Hold) -> str:
        """Handle value and access in a few words, such as ``handle 0x8C4, read``."""
        if hold.handle is None:
            return ""
        access = FileAccess.summary(hold.access)
        return f"handle {hold.handle_text}" + (f", {access.lower()}" if access else "")

    @classmethod
    def hold_details(cls, process: HoldingProcess, hold: Hold) -> str:
        """Everything Unlatch knows about one hold, for investigation."""
        owner = cls.process_title(process)
        lines = [hold.path]
        if hold.kind is HoldKind.HANDLE:
            lines.append(f"Open handle {hold.handle_text} in {owner}")
            if hold.access is not None:
                lines.append(
                    f"Access: {FileAccess.summary(hold.access).lower()} "
                    f"(mask 0x{hold.access:08X})"
                )
                lines.extend(f"  {name}" for name in FileAccess.rights(hold.access))
            lines.append(
                "Whether this handle blocks a rename, edit, or delete depends on "
                "the sharing mode the program chose when it opened the item, "
                "which Windows does not reveal to other programs."
            )
        elif hold.kind is HoldKind.MODULE:
            lines.append(f"Loaded module (DLL) in {owner}")
            lines.append(
                "Windows keeps a loaded module locked until the program unloads "
                "it or exits; only ending the process frees it."
            )
        else:
            lines.append(f"Program file of {owner}")
            lines.append(
                "Windows keeps a running program's file locked; only ending the "
                "process frees it."
            )
        return "\n".join(lines)

    @classmethod
    def headline(cls, report: ScanReport, *, short: bool = False) -> str:
        """Summarize the outcome in one sentence."""
        subject = cls.target_summary(report, short=short)
        count = len(report.processes)
        if count == 0:
            return f"Nothing is holding {subject}."
        noun = "process" if count == 1 else "processes"
        verb = "is" if len(report.targets) == 1 else "are"
        return f"{subject} {verb} held by {count} {noun}."

    @staticmethod
    def visibility_note(report: ScanReport) -> str | None:
        """Explain what the scan could not see, or None when it saw everything."""
        if report.elevated or report.inaccessible == 0:
            return None
        noun = "process" if report.inaccessible == 1 else "processes"
        return (
            f"{report.inaccessible} {noun} could not be inspected without "
            "administrator rights. Run as administrator to include them."
        )

    @classmethod
    def text(cls, report: ScanReport, *, color: bool = False) -> str:
        """Full plain-text report; ``color`` adds terminal emphasis."""
        style = TextStyle(enabled=color)
        tone = style.green if report.is_free else style.yellow
        lines = [style.bold(tone(cls.headline(report)))]
        for process in report.processes:
            lines.append("")
            lines.append(style.bold(cls.process_title(process)))
            width = max(len(hold.kind.label) for hold in process.holds)
            lines.extend(
                f"  {style.dim(f'{hold.kind.label:<{width}}')}  {hold.path}"
                + (
                    f"  {style.dim(f'({facts})')}"
                    if (facts := cls.hold_facts(hold))
                    else ""
                )
                for hold in process.holds
            )
        notes = [cls.visibility_note(report), *report.warnings]
        extra = [style.dim(note) for note in notes if note is not None]
        if extra:
            lines.append("")
            lines.extend(extra)
        return "\n".join(lines) + "\n"

    @staticmethod
    def json(report: ScanReport) -> str:
        """Report as indented JSON."""
        return json.dumps(report.to_dict(), indent=2) + "\n"

    @classmethod
    def action_text(cls, verb: str, summary: ActionSummary) -> str:
        """Describe the outcome of an action on several processes."""
        lines = [f"{verb}: {cls.process_title(p)}" for p in summary.succeeded]
        lines.extend(
            f"Failed: {cls.process_title(p)}: {reason}" for p, reason in summary.failed
        )
        return "\n".join(lines) + ("\n" if lines else "")
