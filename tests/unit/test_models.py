"""Tests for the result model."""

from __future__ import annotations

import json

import pytest

from tests.builders import FILE, holding, identity, report
from unlatch.models import Hold, HoldingProcess, HoldKind, ProcessDetails, Target


class TestHoldKind:
    """Tests for HoldKind."""

    @pytest.mark.parametrize(
        ("kind", "label"),
        [
            (HoldKind.HANDLE, "Open handle"),
            (HoldKind.MODULE, "Loaded module"),
            (HoldKind.IMAGE, "Program file"),
        ],
    )
    def test_label(self, kind: HoldKind, label: str) -> None:
        """Each kind has a plain-language label."""
        assert kind.label == label


class TestHold:
    """Tests for Hold."""

    def test_holds_sort_by_path_then_kind(self) -> None:
        """Holds order by path first, so a process lists its files together."""
        holds = [
            Hold(r"C:\b", HoldKind.HANDLE, 1),
            Hold(r"C:\a", HoldKind.MODULE),
            Hold(r"C:\a", HoldKind.HANDLE, 2),
        ]

        assert [(h.path, h.kind) for h in sorted(holds)] == [
            (r"C:\a", HoldKind.HANDLE),
            (r"C:\a", HoldKind.MODULE),
            (r"C:\b", HoldKind.HANDLE),
        ]

    def test_to_dict(self) -> None:
        """A hold serializes its path, kind value, handle, and access mask."""
        assert Hold(FILE, HoldKind.HANDLE, 0x40, 0x12019F).to_dict() == {
            "path": FILE,
            "kind": "handle",
            "handle": 0x40,
            "access": 0x12019F,
        }

    @pytest.mark.parametrize(
        ("handle", "expected"), [(None, ""), (0x4, "0x4"), (0x8C4, "0x8C4")]
    )
    def test_handle_text_is_upper_hex(self, handle: int | None, expected: str) -> None:
        """The handle value reads like Windows tools show it."""
        assert Hold(FILE, HoldKind.HANDLE, handle).handle_text == expected


class TestHoldingProcess:
    """Tests for HoldingProcess."""

    def test_handle_holds_excludes_modules_and_images(self) -> None:
        """Only open handles are releasable."""
        handle = Hold(FILE, HoldKind.HANDLE, 4)
        process = holding(
            holds=[handle, Hold(FILE, HoldKind.MODULE), Hold(FILE, HoldKind.IMAGE)]
        )

        assert process.handle_holds == (handle,)

    def test_shortcut_properties(self) -> None:
        """Pid and name read through to the identity."""
        process = holding(42, "x.exe")

        assert (process.pid, process.name) == (42, "x.exe")

    def test_to_dict(self) -> None:
        """A process serializes its identity and holds."""
        result = holding(7, "x.exe").to_dict()

        assert result == {
            "pid": 7,
            "name": "x.exe",
            "exe": r"C:\Program Files\App\app.exe",
            "user": r"PC\me",
            "created": 1000.0,
            "command_line": None,
            "working_dir": None,
            "parent_pid": None,
            "parent_name": None,
            "threads": None,
            "handles": None,
            "memory": None,
            "holds": [{"path": FILE, "kind": "handle", "handle": 0x40, "access": None}],
        }

    def test_to_dict_includes_details(self) -> None:
        """Command line, folder, parent, and resource use are serialized."""
        details = ProcessDetails("app.exe /x", r"C:\work", 4, "explorer.exe", 3, 9, 512)

        result = HoldingProcess(identity(), (), details).to_dict()

        assert {k: result[k] for k in details.to_dict()} == {
            "command_line": "app.exe /x",
            "working_dir": r"C:\work",
            "parent_pid": 4,
            "parent_name": "explorer.exe",
            "threads": 3,
            "handles": 9,
            "memory": 512,
        }


class TestScanReport:
    """Tests for ScanReport."""

    def test_free_when_no_processes(self) -> None:
        """A report without processes is free and has no holds."""
        result = report()

        assert (result.is_free, result.hold_count) == (True, 0)

    def test_hold_count_sums_all_processes(self) -> None:
        """hold_count adds up every process's holds."""
        two = holding(
            2, holds=[Hold(FILE, HoldKind.HANDLE, 1), Hold(FILE, HoldKind.MODULE)]
        )

        result = report([holding(1), two])

        assert (result.is_free, result.hold_count) == (False, 3)

    def test_to_dict_is_json_serializable(self) -> None:
        """The dictionary form round-trips through JSON with rounded duration."""
        result = report(
            [holding()],
            targets=[Target(FILE, is_dir=False)],
            inaccessible=3,
            duration=0.123456,
            warnings=["w"],
        ).to_dict()

        assert json.loads(json.dumps(result)) == result
        assert result["duration"] == 0.1235
        assert result["targets"] == [{"path": FILE, "is_dir": False}]
        assert (result["elevated"], result["inaccessible"], result["warnings"]) == (
            False,
            3,
            ["w"],
        )
