"""Render scan reports and action results as text or JSON."""

from __future__ import annotations

import json

from unlatch.core.actions import ActionSummary
from unlatch.models import HoldingProcess, ScanReport


class ReportFormatter:
    """Plain-text and JSON views of a scan report, shared by CLI and GUI."""

    @staticmethod
    def target_summary(report: ScanReport) -> str:
        """Describe the targets in a few words."""
        targets = report.targets
        if len(targets) == 1:
            return targets[0].path
        return f"{len(targets)} items"

    @staticmethod
    def process_title(process: HoldingProcess) -> str:
        """One-line title for a process, such as ``app.exe (PID 42, user)``."""
        details = [f"PID {process.pid}"]
        if process.identity.user is not None:
            details.append(process.identity.user)
        return f"{process.name} ({', '.join(details)})"

    @classmethod
    def headline(cls, report: ScanReport) -> str:
        """Summarize the outcome in one sentence."""
        subject = cls.target_summary(report)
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
    def text(cls, report: ScanReport) -> str:
        """Full plain-text report."""
        lines = [cls.headline(report)]
        for process in report.processes:
            lines.append("")
            lines.append(cls.process_title(process))
            width = max(len(hold.kind.label) for hold in process.holds)
            lines.extend(
                f"  {hold.kind.label:<{width}}  {hold.path}" for hold in process.holds
            )
        notes = [cls.visibility_note(report), *report.warnings]
        extra = [note for note in notes if note is not None]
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
