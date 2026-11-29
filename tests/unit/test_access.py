"""Tests for the plain-language file access names."""

from __future__ import annotations

import pytest

from unlatch.core.access import FileAccess


class TestSummary:
    """Tests for FileAccess.summary."""

    @pytest.mark.parametrize(
        ("mask", "expected"),
        [
            (None, ""),
            (0x0012_0089, "Read"),
            (0x0012_019F, "Read, write"),
            (0x0013_01BF, "Read, write, execute, delete"),
            (0x0010_0020, "Execute"),
            (0x0011_0080, "Delete"),
            (0x0010_0080, "Attributes only"),
            (0x0010_0000, "No data access"),
            (0x0000_0004, "Write"),
        ],
    )
    def test_names_what_the_handle_may_do(
        self, mask: int | None, expected: str
    ) -> None:
        """Data rights become a few words; metadata-only handles say so."""
        assert FileAccess.summary(mask) == expected, f"mask {mask!r}"


class TestRights:
    """Tests for FileAccess.rights."""

    def test_none_has_no_rights(self) -> None:
        """An unknown mask lists nothing."""
        assert FileAccess.rights(None) == []

    def test_lists_each_right_in_bit_order(self) -> None:
        """Every set bit is named, lowest first."""
        assert FileAccess.rights(0x0011_0081) == [
            "Read data or list folder",
            "Read attributes",
            "Delete",
            "Synchronize",
        ]

    def test_unknown_bits_are_shown_in_hex(self) -> None:
        """Bits outside the file rights are kept, not dropped."""
        assert FileAccess.rights(0x0200_0001) == [
            "Read data or list folder",
            "Other rights 0x2000000",
        ]
