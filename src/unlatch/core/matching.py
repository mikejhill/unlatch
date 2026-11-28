"""Windows path normalization and target matching, independent of the host OS."""

from __future__ import annotations

import ntpath
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from unlatch.exceptions import TargetError
from unlatch.models import Target

_EXTENDED_UNC_PREFIX = "\\\\?\\UNC\\"
_EXTENDED_PREFIX = "\\\\?\\"
_NT_DEVICE_PREFIX = "\\??\\"

# Files Windows can map as executable images (programs, libraries, drivers)
MODULE_SUFFIXES = frozenset({
    ".acm", ".ax", ".cpl", ".dll", ".drv", ".efi", ".exe", ".mui", ".node",
    ".ocx", ".pyd", ".scr", ".sys", ".tsp", ".winmd",
})  # fmt: skip


class WindowsPath:
    """Pure helpers for Windows path strings."""

    @staticmethod
    def display(path: str) -> str:
        """Return the path as a user would type it, without extended prefixes."""
        text = path.replace("/", "\\")
        if text.startswith(_EXTENDED_UNC_PREFIX):
            text = "\\\\" + text[len(_EXTENDED_UNC_PREFIX) :]
        elif text.startswith((_EXTENDED_PREFIX, _NT_DEVICE_PREFIX)):
            text = text[len(_EXTENDED_PREFIX) :]
        if not text:
            return text
        # Paths from Windows are already normal; only user input needs normpath
        if "\\." in text or "\\\\" in text[1:] or text.endswith("\\"):
            text = ntpath.normpath(text)
        if len(text) == 2 and text[1] == ":":  # noqa: PLR2004 - bare drive "C:"
            return text + "\\"
        return text

    @classmethod
    def key(cls, path: str) -> str:
        """Return the comparison key: displayed form, upper-cased, no trailing slash.

        Windows compares names by upper-casing each character on its own (no
        length-changing mappings such as German sharp s), so the key does too.
        """
        text = cls.display(path)
        upper = text.upper()
        if len(upper) != len(text):
            upper = "".join(
                char.upper() if len(char.upper()) == 1 else char for char in text
            )
        return upper.rstrip("\\")

    @staticmethod
    def is_absolute(path: str) -> bool:
        """True for a drive-rooted or UNC path, such as ``C:/x`` or ``//host/share``."""
        drive, rest = ntpath.splitdrive(path.replace("/", "\\"))
        return bool(drive) and (drive.startswith("\\\\") or rest.startswith("\\"))


@dataclass(frozen=True, slots=True)
class TargetSpec:
    """A target plus every spelling of its path that should match it."""

    target: Target
    aliases: tuple[str, ...] = ()

    @classmethod
    def of(cls, path: str, *, is_dir: bool, aliases: Iterable[str] = ()) -> TargetSpec:
        """Build a spec, validating that every spelling is absolute."""
        spellings = (path, *aliases)
        for spelling in spellings:
            if not WindowsPath.is_absolute(spelling):
                raise TargetError(f"Target path must be absolute: {spelling!r}")
        return cls(Target(WindowsPath.display(path), is_dir), tuple(aliases))

    def match_keys(self) -> tuple[str, ...]:
        """Comparison keys for the path and all aliases, without duplicates."""
        spellings = (self.target.path, *self.aliases)
        return tuple(dict.fromkeys(WindowsPath.key(path) for path in spellings))


class TargetMatcher:
    """Decide whether a path is a target file or lies inside a target folder."""

    def __init__(self, specs: Sequence[TargetSpec]) -> None:
        if not specs:
            raise TargetError("At least one target is required")
        self._targets = tuple(spec.target for spec in specs)
        self._exact: dict[str, Target] = {}
        self._folders: dict[str, Target] = {}
        for spec in specs:
            for key in spec.match_keys():
                self._exact.setdefault(key, spec.target)
                if spec.target.is_dir:
                    self._folders.setdefault(key, spec.target)

    @property
    def targets(self) -> tuple[Target, ...]:
        """The targets in the order they were given."""
        return self._targets

    @property
    def has_folders(self) -> bool:
        """True when at least one target is a folder."""
        return bool(self._folders)

    def could_hold_modules(self) -> bool:
        """True when a loaded module or program image could match a target."""
        return self.has_folders or any(
            ntpath.splitext(target.path)[1].casefold() in MODULE_SUFFIXES
            for target in self._targets
        )

    def match(self, path: str) -> Target | None:
        """Return the target that ``path`` is, or is inside, or None."""
        key = WindowsPath.key(path)
        if not key:
            return None
        exact = self._exact.get(key)
        if exact is not None or not self._folders:
            return exact
        return self._enclosing_folder(key)

    def _enclosing_folder(self, key: str) -> Target | None:
        """Walk up the ancestors of ``key`` looking for a folder target."""
        end = key.rfind("\\")
        while end > 0:
            folder = self._folders.get(key[:end])
            if folder is not None:
                return folder
            end = key.rfind("\\", 0, end)
        return None
