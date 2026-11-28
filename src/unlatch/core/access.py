"""Plain-language names for the access rights a file handle was opened with."""

from __future__ import annotations

# Specific and standard rights for file and directory objects (winnt.h)
_RIGHTS: tuple[tuple[int, str], ...] = (
    (0x0000_0001, "Read data or list folder"),
    (0x0000_0002, "Write data or add file"),
    (0x0000_0004, "Append data or add subfolder"),
    (0x0000_0008, "Read extended attributes"),
    (0x0000_0010, "Write extended attributes"),
    (0x0000_0020, "Execute or traverse"),
    (0x0000_0040, "Delete children"),
    (0x0000_0080, "Read attributes"),
    (0x0000_0100, "Write attributes"),
    (0x0001_0000, "Delete"),
    (0x0002_0000, "Read permissions"),
    (0x0004_0000, "Change permissions"),
    (0x0008_0000, "Take ownership"),
    (0x0010_0000, "Synchronize"),
)

_READ = 0x0000_0001
_WRITE = 0x0000_0002 | 0x0000_0004
_EXECUTE = 0x0000_0020
_DELETE = 0x0001_0000
_METADATA = 0x0000_0008 | 0x0000_0010 | 0x0000_0080 | 0x0000_0100 | 0x0002_0000


class FileAccess:
    """Describe a granted access mask the way a user would think of it."""

    @staticmethod
    def summary(mask: int | None) -> str:
        """A few words, such as ``Read, write`` or ``Attributes only``."""
        if mask is None:
            return ""
        words = [
            word
            for bits, word in (
                (_READ, "read"),
                (_WRITE, "write"),
                (_EXECUTE, "execute"),
                (_DELETE, "delete"),
            )
            if mask & bits
        ]
        if not words:
            words = ["attributes only"] if mask & _METADATA else ["no data access"]
        text = ", ".join(words)
        return text[0].upper() + text[1:]

    @staticmethod
    def rights(mask: int | None) -> list[str]:
        """Every right in the mask by name; unknown bits are shown in hex."""
        if mask is None:
            return []
        names = [name for bit, name in _RIGHTS if mask & bit]
        known = 0
        for bit, _name in _RIGHTS:
            known |= bit
        unknown = mask & ~known
        if unknown:
            names.append(f"Other rights 0x{unknown:X}")
        return names
