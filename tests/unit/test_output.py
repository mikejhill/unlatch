"""Tests for text and JSON rendering of reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from tests.builders import FILE, FOLDER, holding, identity, report
from unlatch.core.actions import ActionSummary
from unlatch.models import Hold, HoldingProcess, HoldKind, ProcessDetails, Target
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
            f"  Open handle    {FILE}  (handle 0x1)\n"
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
        assert lines[3] == (
            f"  \x1b[2mOpen handle\x1b[0m  {FILE}  \x1b[2m(handle 0x40)\x1b[0m"
        )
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


class TestHoldDetails:
    """Tests for the per-hold facts and details."""

    def test_facts_name_handle_and_access(self) -> None:
        """A handle hold shows its value and what it may do."""
        hold = Hold(FILE, HoldKind.HANDLE, 0x8C4, 0x0012_019F)

        assert ReportFormatter.hold_facts(hold) == "handle 0x8C4, read, write"

    def test_facts_are_empty_for_modules(self) -> None:
        """A module has no handle to show."""
        assert ReportFormatter.hold_facts(Hold(FILE, HoldKind.MODULE)) == ""

    def test_handle_details_list_mask_rights_and_sharing_caveat(self) -> None:
        """Details give the owner, the mask, each right, and what is unknown."""
        hold = Hold(FILE, HoldKind.HANDLE, 0x8C4, 0x0011_0081)

        lines = ReportFormatter.hold_details(holding(), hold).splitlines()

        assert lines[:7] == [
            FILE,
            r"Open handle 0x8C4 in app.exe (PID 100, PC\me)",
            "Access: read, delete (mask 0x00110081)",
            "  Read data or list folder",
            "  Read attributes",
            "  Delete",
            "  Synchronize",
        ]
        assert "sharing mode" in lines[7]

    def test_module_details_say_only_ending_frees_it(self) -> None:
        """A module cannot be closed like a handle, and the details say so."""
        details = ReportFormatter.hold_details(holding(), Hold(FILE, HoldKind.MODULE))

        assert "Loaded module (DLL) in app.exe" in details
        assert "only ending the process frees it" in details

    def test_program_file_details_say_only_ending_frees_it(self) -> None:
        """A running program's file is freed by ending it."""
        details = ReportFormatter.hold_details(holding(), Hold(FILE, HoldKind.IMAGE))

        assert "Program file of app.exe" in details
        assert "only ending the process frees it" in details


class TestProcessDetails:
    """Labeled facts about a process."""

    @staticmethod
    def full() -> HoldingProcess:
        """A process with every fact known."""
        details = ProcessDetails(
            command_line='app.exe "a b"',
            working_dir=r"C:\work",
            parent_pid=4,
            parent_name="explorer.exe",
            threads=3,
            handles=9,
            memory=5 * 1024 * 1024,
        )
        return HoldingProcess(identity(), (), details)

    def test_rows_list_every_known_fact_in_order(self) -> None:
        """Rows name the process, program, command line, and the rest in order."""
        started = (
            datetime.fromtimestamp(1000.0, UTC)
            .astimezone()
            .strftime("%Y-%m-%d %H:%M:%S")
        )

        result = ReportFormatter.process_rows(self.full())

        assert result == [
            ("Process", "app.exe (PID 100)"),
            ("Program", r"C:\Program Files\App\app.exe"),
            ("Command Line", 'app.exe "a b"'),
            ("Working Folder", r"C:\work"),
            ("User", r"PC\me"),
            ("Parent", "explorer.exe (PID 4)"),
            ("Started", started),
            ("Threads", "3"),
            ("Handles", "9"),
            ("Memory", "5.0 MB"),
        ]

    def test_rows_leave_out_refused_facts(self) -> None:
        """Facts Windows refused are left out, not shown empty."""
        process = HoldingProcess(
            identity(user=None, created=None, exe=None), (), ProcessDetails()
        )

        assert ReportFormatter.process_rows(process) == [
            ("Process", "app.exe (PID 100)")
        ]

    def test_parent_without_name_shows_pid(self) -> None:
        """A parent whose name is unknown is shown by PID."""
        process = HoldingProcess(identity(), (), ProcessDetails(parent_pid=4))

        assert ("Parent", "PID 4") in ReportFormatter.process_rows(process)

    def test_details_text_is_one_fact_per_line(self) -> None:
        """The text form puts each fact on its own line."""
        result = ReportFormatter.process_details(self.full()).splitlines()

        assert result[0] == "Process: app.exe (PID 100)"
        assert "Working Folder: C:\\work" in result

    def test_memory_units(self) -> None:
        """Sizes use bytes, KB, MB, and GB."""
        sizes = [0, 1023, 1024, 1536, 1024**2, 3 * 1024**3, 5000 * 1024**3]

        result = [ReportFormatter.memory_text(size) for size in sizes]

        assert result == [
            "0 bytes",
            "1023 bytes",
            "1.0 KB",
            "1.5 KB",
            "1.0 MB",
            "3.0 GB",
            "5000.0 GB",
        ]
