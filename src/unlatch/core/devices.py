r"""Translate kernel device paths into paths the user recognizes.

The kernel names an open file by device, for example
``\Device\HarddiskVolume3\Users\me\a.txt``. Users know it as
``C:\Users\me\a.txt``, or as a folder mount such as ``D:\Data\a.txt``, or as a
network path ``\\server\share\a.txt``. :class:`DevicePathMap` holds the
device-to-mount table and does the translation as pure string work, so it is
tested on any OS.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

_DEVICE = "\\Device\\"
# The multiple UNC provider: every network path, including \\wsl.localhost
_MUP = "\\Device\\Mup\\"


class DevicePathMap:
    """Longest-prefix map from kernel device names to drive or folder mounts."""

    def __init__(self, mounts: Mapping[str, str]) -> None:
        cleaned: dict[str, str] = {}
        for device, mount in mounts.items():
            key = device.rstrip("\\").casefold()
            if key.startswith(_DEVICE.casefold()) and mount:
                cleaned.setdefault(key, mount.rstrip("\\") + "\\")
        # Longest device names first, so HarddiskVolume10 beats HarddiskVolume1
        self._mounts = sorted(cleaned.items(), key=lambda item: -len(item[0]))

    @classmethod
    def build(
        cls,
        drives: Mapping[str, str],
        volumes: Iterable[tuple[str, Iterable[str]]],
    ) -> DevicePathMap:
        """Combine drive letters and volume mount points into one map.

        Args:
            drives: Drive letter (``"C:"``) to its device (``QueryDosDevice``).
            volumes: Pairs of a volume's device and the paths it is mounted at.
                A drive letter mount wins over folder mounts of the same volume.
        """
        mounts: dict[str, str] = {}
        for drive, device in sorted(drives.items()):
            mounts.setdefault(device, drive.rstrip("\\") + "\\")
        for device, paths in volumes:
            ordered = sorted(paths, key=lambda path: (len(path) > 3, path.casefold()))  # noqa: PLR2004 - "C:\" is 3
            if ordered:
                mounts.setdefault(device, ordered[0])
        return cls(mounts)

    def __len__(self) -> int:
        """Number of known devices."""
        return len(self._mounts)

    def to_dos(self, nt_path: str) -> str | None:
        """Return the user-facing path for a kernel path, or None if unknown."""
        folded = nt_path.casefold()
        if folded.startswith(_MUP.casefold()):
            rest = nt_path[len(_MUP) :].lstrip("\\")
            return "\\\\" + rest if rest else None
        for device, mount in self._mounts:
            if folded == device:
                return mount
            if folded.startswith(device) and folded[len(device)] == "\\":
                return mount + nt_path[len(device) + 1 :]
        return None
