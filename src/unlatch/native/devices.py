"""Read this machine's drive letters and volume mount points."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import string

from unlatch.core.devices import DevicePathMap
from unlatch.native.win32 import INVALID_HANDLE_VALUE, Win32

_DEVICE_CHARS = 1024
_VOLUME_CHARS = 64
_MULTI_SZ_CHARS = 4096


class DeviceMounts:
    """Enumerate devices with the documented volume management APIs."""

    def __init__(self) -> None:
        self._buffer = ctypes.create_unicode_buffer(_DEVICE_CHARS)

    def device_of(self, name: str) -> str | None:
        """Return the first device ``QueryDosDevice`` reports for a DOS name."""
        length = Win32.QueryDosDeviceW(name, self._buffer, _DEVICE_CHARS)
        if not length:
            return None
        value = str(self._buffer.value)
        return value or None

    def drives(self) -> dict[str, str]:
        """Map each drive letter in use to its device."""
        found: dict[str, str] = {}
        for letter in string.ascii_uppercase:
            device = self.device_of(f"{letter}:")
            if device is not None:
                found[f"{letter}:"] = device
        return found

    def volumes(self) -> list[tuple[str, list[str]]]:
        """List each volume's device with every path it is mounted at."""
        name = ctypes.create_unicode_buffer(_VOLUME_CHARS)
        search = Win32.FindFirstVolumeW(name, _VOLUME_CHARS)
        if not search or search == INVALID_HANDLE_VALUE:
            return []
        found: list[tuple[str, list[str]]] = []
        try:
            while True:
                volume = name.value  # \\?\Volume{GUID}\
                device = self.device_of(volume[4:].rstrip("\\"))
                paths = self._mount_paths(volume)
                if device is not None and paths:
                    found.append((device, paths))
                if not Win32.FindNextVolumeW(search, name, _VOLUME_CHARS):
                    break
        finally:
            Win32.FindVolumeClose(search)
        return found

    @staticmethod
    def _mount_paths(volume: str) -> list[str]:
        """Drive letters and folders where ``volume`` is mounted."""
        buffer = ctypes.create_unicode_buffer(_MULTI_SZ_CHARS)
        needed = ctypes.wintypes.DWORD()
        if not Win32.GetVolumePathNamesForVolumeNameW(
            volume, buffer, _MULTI_SZ_CHARS, ctypes.byref(needed)
        ):
            return []
        text = ctypes.wstring_at(ctypes.addressof(buffer), needed.value)
        return [path for path in text.split("\0") if path]

    @classmethod
    def current_map(cls) -> DevicePathMap:
        """The device map for this machine right now."""
        mounts = cls()
        return DevicePathMap.build(mounts.drives(), mounts.volumes())
