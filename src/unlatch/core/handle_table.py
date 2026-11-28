"""Parse the raw buffer returned for ``SystemExtendedHandleInformation``.

The buffer is a ``SYSTEM_HANDLE_INFORMATION_EX`` header (handle count and a
reserved pointer-sized field) followed by ``SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX``
records. A busy system can have millions of handles, so lookups scan single
columns of the table as bytes instead of decoding every record. Parsing is
pure, so it is tested on any OS with synthetic buffers.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from unlatch.exceptions import PlatformError

_POINTER_FORMATS = {8: "Q", 4: "I"}
_COLUMN_FORMATS: dict[int, Literal["H", "I", "Q"]] = {2: "H", 4: "I", 8: "Q"}

type Buffer = bytes | bytearray | memoryview


@dataclass(frozen=True, slots=True)
class HandleEntry:
    """One open handle in the system handle table."""

    object_address: int
    pid: int
    handle: int
    access: int
    type_index: int


@dataclass(frozen=True, slots=True)
class _Column:
    """Byte offset and width of one record field."""

    offset: int
    size: int


class HandleTable:
    """Decoder for the extended system handle table layout."""

    def __init__(self, pointer_size: int = 8) -> None:
        pointer = _POINTER_FORMATS.get(pointer_size)
        if pointer is None:
            raise PlatformError(f"Unsupported pointer size: {pointer_size}")
        self._header = struct.Struct(f"<{pointer}{pointer}")
        # Object, UniqueProcessId, HandleValue, GrantedAccess,
        # CreatorBackTraceIndex, ObjectTypeIndex, HandleAttributes, Reserved
        self._entry = struct.Struct(f"<{pointer}{pointer}{pointer}LHHLL")
        self._pid = _Column(pointer_size, pointer_size)
        self._handle = _Column(2 * pointer_size, pointer_size)
        self._type = _Column(3 * pointer_size + 6, 2)

    @property
    def header_size(self) -> int:
        """Size in bytes of the table header."""
        return self._header.size

    @property
    def entry_size(self) -> int:
        """Size in bytes of one table entry."""
        return self._entry.size

    def encode(self, entries: Iterable[HandleEntry]) -> bytes:
        """Build a buffer in the native layout (used by tests and benchmarks)."""
        items = list(entries)
        body = b"".join(
            self._entry.pack(
                item.object_address,
                item.pid,
                item.handle,
                item.access,
                0,
                item.type_index,
                0,
                0,
            )
            for item in items
        )
        return self._header.pack(len(items), 0) + body

    def parse(self, buffer: Buffer) -> Iterator[HandleEntry]:
        """Yield every entry in ``buffer``.

        Raises:
            PlatformError: The buffer is shorter than its declared entry count.
        """
        body = self._body(buffer)
        for row in range(len(body) // self._entry.size):
            yield self._row(body, row)

    def select(self, buffer: Buffer, type_index: int) -> list[HandleEntry]:
        """Return only the entries whose object type is ``type_index``."""
        body = self._body(buffer)
        return [
            self._row(body, row) for row in self._rows(body, self._type, type_index)
        ]

    def type_index_of(self, buffer: Buffer, pid: int, handle: int) -> int:
        """Return the object type index of a handle known to be in the table.

        Raises:
            PlatformError: The handle is not in the table.
        """
        body = self._body(buffer)
        for row in self._rows(body, self._pid, pid):
            entry = self._row(body, row)
            if entry.handle == handle:
                return entry.type_index
        raise PlatformError(f"Probe handle {handle:#x} of process {pid} not found")

    def _body(self, buffer: Buffer) -> memoryview:
        """Return the validated records section as a byte view."""
        view = memoryview(buffer).cast("B")
        if len(view) < self._header.size:
            raise PlatformError("Handle table buffer is shorter than its header")
        count, _ = self._header.unpack_from(view, 0)
        start = self._header.size
        end = start + count * self._entry.size
        if end > len(view):
            raise PlatformError(
                f"Handle table declares {count} entries but the buffer holds "
                f"{(len(view) - start) // self._entry.size}"
            )
        return view[start:end]

    def _row(self, body: memoryview, row: int) -> HandleEntry:
        """Decode one record."""
        address, pid, handle, access, _, type_index, _, _ = self._entry.unpack_from(
            body, row * self._entry.size
        )
        return HandleEntry(address, pid, handle, access, type_index)

    def _rows(self, body: memoryview, column: _Column, value: int) -> list[int]:
        """Return the row numbers whose ``column`` equals ``value``."""
        size = column.size
        if not 0 <= value < 1 << (8 * size):
            return []
        stride = self._entry.size // size
        cells = body.cast(_COLUMN_FORMATS[size])[column.offset // size :: stride]
        data = cells.tobytes()
        needle = value.to_bytes(size, "little")
        rows: list[int] = []
        position = data.find(needle)
        while position != -1:
            if position % size == 0:
                rows.append(position // size)
                position = data.find(needle, position + size)
            else:
                position = data.find(needle, position + 1)
        return rows
