"""Tests for text and JSON rendering of reports."""

from __future__ import annotations

import json

from tests.builders import FILE, FOLDER, holding, report
from unlatch.core.actions import ActionSummary
from unlatch.models import Hold, HoldKind, Target
from unlatch.output import ReportFormatter


class TestHeadline:
    """Tests for ReportFormatter.headline."""

    def test_free_single_target(self) -> None:
        """A free file is named in the headline."""
        assert ReportFormatter.headline(report()) == f"Nothing is holding {FILE}."

    def test_one_process(self) -> None:
        """One process uses the singular noun."""
        result = ReportFormatter.headline(report([holding()]))

        assert result == f"{FILE} is held by 1 process."

    def test_several_processes_and_targets(self) -> None:
        """Several targets are counted; several processes use the plural."""
        targets = [Target(FILE, is_dir=False), Target(FOLDER, is_dir=True)]

        result = ReportFormatter.headline(
            report([holding(1), holding(2)], targets=targets)
        )

        assert result == "2 items are held by 2 processes."


class TestProcessTitle:
    """Tests for ReportFormatter.process_title."""

    def test_includes_user_when_known(self) -> None:
        """The title names the process, PID, and user."""
        assert ReportFormatter.process_title(holding()) == r"app.exe (PID 100, PC\me)"

    def test_omits_unknown_user(self) -> None:
        """Without a user, only the PID is shown."""
        assert ReportFormatter.process_title(holding(user=None)) == "app.exe (PID 100)"


class TestVisibilityNote:
    """Tests for ReportFormatter.visibility_note."""

    def test_none_when_elevated(self) -> None:
        """An elevated scan sees everything."""
        assert (
            ReportFormatter.visibility_note(report(elevated=True, inaccessible=5))
            is None
        )

    def test_none_when_nothing_hidden(self) -> None:
        """A standard scan that could open every process has no note."""
        assert ReportFormatter.visibility_note(report(inaccessible=0)) is None

    def test_singular_and_plural(self) -> None:
        """The note counts hidden processes with the right noun."""
        one = ReportFormatter.visibility_note(report(inaccessible=1))
        many = ReportFormatter.visibility_note(report(inaccessible=12))

        assert one is not None
        assert one.startswith("1 process could not")
        assert many is not None
        assert many.startswith("12 processes could not")
        assert "Run as administrator" in many


class TestText:
    """Tests for ReportFormatter.text."""

    def test_full_report_layout(self) -> None:
        """Processes list their holds with aligned labels; notes come last."""
        process = holding(
            holds=[Hold(FILE, HoldKind.HANDLE, 1), Hold(r"C:\x.dll", HoldKind.MODULE)]
        )

        result = ReportFormatter.text(
            report([process], inaccessible=2, warnings=["1 handle did not respond."])
        )

        assert result == (
            f"{FILE} is held by 1 process.\n"
            "\n"
            "app.exe (PID 100, PC\\me)\n"
            f"  Open handle    {FILE}\n"
            "  Loaded module  C:\\x.dll\n"
            "\n"
            "2 processes could not be inspected without administrator rights. "
            "Run as administrator to include them.\n"
            "1 handle did not respond.\n"
        )

    def test_free_report_is_one_line(self) -> None:
        """A free report with nothing hidden is just the headline."""
        assert ReportFormatter.text(report(elevated=True)) == (
            f"Nothing is holding {FILE}.\n"
        )


class TestJson:
    """Tests for ReportFormatter.json."""

    def test_json_matches_dict_form(self) -> None:
        """The JSON text parses to the report's dictionary form."""
        data = report([holding()])

        assert json.loads(ReportFormatter.json(data)) == data.to_dict()


class TestActionText:
    """Tests for ReportFormatter.action_text."""

    def test_lists_successes_then_failures(self) -> None:
        """Each process gets one line naming the outcome."""
        summary = ActionSummary(
            succeeded=[holding(1)], failed=[(holding(2, user=None), "denied")]
        )

        result = ReportFormatter.action_text("Ended", summary)

        assert result == (
            "Ended: app.exe (PID 1, PC\\me)\nFailed: app.exe (PID 2): denied\n"
        )

    def test_empty_summary_is_empty_text(self) -> None:
        """Nothing attempted prints nothing."""
        assert ReportFormatter.action_text("Ended", ActionSummary()) == ""


class TestColorText:
    """Tests for terminal emphasis in the text report."""

    def test_held_headline_is_bold_yellow_and_notes_dim(self) -> None:
        """Color marks the headline by outcome and dims labels and notes."""
        result = ReportFormatter.text(report([holding()], inaccessible=1), color=True)

        lines = result.splitlines()
        assert lines[0] == f"\x1b[1m\x1b[33m{FILE} is held by 1 process.\x1b[0m\x1b[0m"
        assert lines[2] == "\x1b[1mapp.exe (PID 100, PC\\me)\x1b[0m"
        assert lines[3] == f"  \x1b[2mOpen handle\x1b[0m  {FILE}"
        assert lines[-1].startswith("\x1b[2m1 process could not")

    def test_free_headline_is_green(self) -> None:
        """A free target's headline uses the success color."""
        result = ReportFormatter.text(report(elevated=True), color=True)

        assert result.startswith("\x1b[1m\x1b[32mNothing is holding")

    def test_plain_text_has_no_escapes(self) -> None:
        """Without color, the report contains no escape sequences."""
        assert "\x1b" not in ReportFormatter.text(report([holding()], inaccessible=1))


class TestShortHeadline:
    """Tests for the window's short headline."""

    def test_short_uses_last_name(self) -> None:
        """The short form names only the file or folder."""
        assert ReportFormatter.headline(report([holding()]), short=True) == (
            "report.docx is held by 1 process."
        )

    def test_short_drive_root_keeps_drive(self) -> None:
        """A drive root has no last name, so the drive is used."""
        result = ReportFormatter.headline(
            report(targets=[Target("C:\\", is_dir=True)]), short=True
        )

        assert result == r"Nothing is holding C:\."
