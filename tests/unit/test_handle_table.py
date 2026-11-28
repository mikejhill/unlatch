"""Tests for the system handle table decoder."""

from __future__ import annotations

import pytest

from unlatch.core.handle_table import HandleEntry, HandleTable
from unlatch.exceptions import PlatformError

ENTRIES = [
    HandleEntry(0x8000_1000, 4, 0x10, 0x1F01FF, 37),
    HandleEntry(0x8000_2000, 1234, 0x44, 0x120089, 40),
    HandleEntry(0, 1234, 0x48, 0x100000, 37),
    HandleEntry(0x8000_3000, 5678, 0x44, 0x12019F, 40),
]


class TestHandleTable:
    """Tests for HandleTable."""

    @pytest.mark.parametrize("pointer_size", [8, 4])
    def test_parse_round_trips_encoded_entries(self, pointer_size: int) -> None:
        """Every encoded entry decodes to the same values, in order."""
        table = HandleTable(pointer_size)

        result = list(table.parse(table.encode(ENTRIES)))

        assert result == ENTRIES

    def test_parse_keeps_full_64_bit_addresses(self) -> None:
        """Kernel addresses above 4 GiB survive decoding on 64-bit."""
        entry = HandleEntry(0xFFFF_8000_0000_1000, 1, 4, 0, 1)
        table = HandleTable(8)

        assert list(table.parse(table.encode([entry]))) == [entry]

    @pytest.mark.parametrize(
        ("pointer_size", "header", "entry"), [(8, 16, 40), (4, 8, 28)]
    )
    def test_layout_sizes(self, pointer_size: int, header: int, entry: int) -> None:
        """The layout matches SYSTEM_HANDLE_INFORMATION_EX on 64- and 32-bit."""
        table = HandleTable(pointer_size)

        assert (table.header_size, table.entry_size) == (header, entry)

    def test_rejects_unknown_pointer_size(self) -> None:
        """Only 4- and 8-byte pointers exist on Windows."""
        with pytest.raises(PlatformError, match="Unsupported pointer size: 2"):
            HandleTable(2)

    @pytest.mark.parametrize("pointer_size", [8, 4])
    def test_select_returns_only_the_requested_type(self, pointer_size: int) -> None:
        """Selecting by type index keeps matching entries in table order."""
        table = HandleTable(pointer_size)

        result = table.select(table.encode(ENTRIES), 40)

        assert result == [ENTRIES[1], ENTRIES[3]]

    def test_select_unknown_type_is_empty(self) -> None:
        """A type with no handles selects nothing."""
        table = HandleTable()

        assert table.select(table.encode(ENTRIES), 99) == []

    def test_select_ignores_matches_across_field_boundaries(self) -> None:
        """A type value hidden in other fields' bytes is not selected."""
        table = HandleTable()
        decoy = HandleEntry(0x2828_2828, 0x2828, 0x2828, 0x2828_2828, 7)

        result = table.select(table.encode([decoy, decoy]), 0x2828)

        assert result == []

    def test_select_finds_value_after_an_unaligned_false_hit(self) -> None:
        """An odd-offset byte match is skipped and the real entry still found."""
        table = HandleTable()
        # Types 0x0100, 0x0000: column bytes 00 01 00 00 hold "01 00" at offset 1
        entries = [
            HandleEntry(0, 1, 4, 0, 0x0100),
            HandleEntry(0, 2, 8, 0, 0x0000),
            HandleEntry(0, 3, 12, 0, 0x0001),
            HandleEntry(0, 4, 16, 0, 0x0001),
        ]

        result = table.select(table.encode(entries), 0x0001)

        assert [entry.pid for entry in result] == [3, 4]

    def test_select_out_of_range_type_is_empty(self) -> None:
        """A type index that cannot fit in 16 bits selects nothing."""
        table = HandleTable()
        buffer = table.encode(ENTRIES)

        assert table.select(buffer, 1 << 16) == []
        assert table.select(buffer, -1) == []

    def test_select_largest_type_index(self) -> None:
        """The largest 16-bit type index is still found."""
        table = HandleTable()
        entry = HandleEntry(0, 1, 4, 0, 0xFFFF)

        assert table.select(table.encode([entry]), 0xFFFF) == [entry]

    def test_type_index_of_finds_probe_handle(self) -> None:
        """The probe's type index is read from its (pid, handle) entry."""
        table = HandleTable()

        result = table.type_index_of(table.encode(ENTRIES), 1234, 0x48)

        assert result == 37

    def test_type_index_of_missing_probe_raises(self) -> None:
        """A probe that is not in the table raises PlatformError."""
        table = HandleTable()

        with pytest.raises(PlatformError, match=r"Probe handle 0x99 of process 1234"):
            table.type_index_of(table.encode(ENTRIES), 1234, 0x99)

    def test_parse_accepts_trailing_slack(self) -> None:
        """Bytes after the declared entries (unused buffer space) are ignored."""
        table = HandleTable()
        buffer = table.encode(ENTRIES[:1]) + bytes(400)

        assert list(table.parse(buffer)) == ENTRIES[:1]
        assert table.select(buffer, 37) == ENTRIES[:1]

    def test_parse_rejects_truncated_buffer(self) -> None:
        """A buffer shorter than its declared count raises PlatformError."""
        table = HandleTable()
        buffer = table.encode(ENTRIES)[:-1]

        with pytest.raises(PlatformError, match=r"declares 4 entries but .* holds 3"):
            list(table.parse(buffer))

    def test_parse_accepts_exact_length(self) -> None:
        """A buffer exactly as long as declared is complete."""
        table = HandleTable()

        assert len(list(table.parse(table.encode(ENTRIES)))) == len(ENTRIES)

    @pytest.mark.parametrize("length", [0, 15])
    def test_parse_rejects_buffer_shorter_than_header(self, length: int) -> None:
        """A buffer without a full header raises PlatformError."""
        with pytest.raises(PlatformError, match="shorter than its header"):
            list(HandleTable().parse(b"\x00" * length))

    def test_parse_header_only_table(self) -> None:
        """A table with zero handles yields nothing."""
        table = HandleTable()

        assert list(table.parse(table.encode([]))) == []
