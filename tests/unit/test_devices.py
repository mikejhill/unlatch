"""Tests for translating kernel device paths into user-facing paths."""

from __future__ import annotations

import pytest

from unlatch.core.devices import DevicePathMap

VOLUME3 = r"\Device\HarddiskVolume3"
VOLUME10 = r"\Device\HarddiskVolume10"
VOLUME1 = r"\Device\HarddiskVolume1"


@pytest.fixture
def devices() -> DevicePathMap:
    """C: and D: drives, plus a volume mounted only in a folder."""
    return DevicePathMap.build(
        {"C:": VOLUME3, "D:": VOLUME10},
        [
            (VOLUME3, ["C:\\"]),
            (VOLUME10, ["D:\\", "C:\\Mounts\\Ten\\"]),
            (VOLUME1, ["C:\\Mounts\\Data\\"]),
        ],
    )


class TestDevicePathMap:
    """Tests for DevicePathMap.to_dos."""

    @pytest.mark.parametrize(
        ("nt_path", "expected"),
        [
            pytest.param(VOLUME3 + r"\Users\a.txt", r"C:\Users\a.txt", id="drive"),
            pytest.param(VOLUME3, "C:\\", id="volume-root"),
            pytest.param(VOLUME3 + "\\", "C:\\", id="volume-root-slash"),
            pytest.param(
                VOLUME10 + r"\x.txt", r"D:\x.txt", id="letter-wins-over-folder"
            ),
            pytest.param(
                VOLUME1 + r"\x.txt", r"C:\Mounts\Data\x.txt", id="folder-mount"
            ),
            pytest.param(
                r"\device\harddiskvolume3\Users", r"C:\Users", id="case-insensitive"
            ),
            pytest.param(
                r"\Device\Mup\server\share\a.txt", r"\\server\share\a.txt", id="network"
            ),
            pytest.param(
                r"\Device\Mup\wsl.localhost\Ubuntu\home",
                r"\\wsl.localhost\Ubuntu\home",
                id="wsl",
            ),
        ],
    )
    def test_translates_known_devices(
        self, devices: DevicePathMap, nt_path: str, expected: str
    ) -> None:
        """Known devices become drive, folder-mount, or UNC paths."""
        assert devices.to_dos(nt_path) == expected

    @pytest.mark.parametrize(
        "nt_path",
        [
            pytest.param(r"\Device\HarddiskVolume31\x", id="longer-device-number"),
            pytest.param(r"\Device\Afd\Endpoint", id="unknown-device"),
            pytest.param(r"\Device\Mup", id="mup-without-path"),
            pytest.param(r"\Device\Mup\\", id="mup-empty-path"),
            pytest.param("", id="empty"),
        ],
    )
    def test_unknown_paths_are_none(self, devices: DevicePathMap, nt_path: str) -> None:
        """Paths on devices the map does not know cannot be translated."""
        assert devices.to_dos(nt_path) is None

    def test_longest_device_wins(self) -> None:
        """HarddiskVolume10 is not mistaken for HarddiskVolume1 plus a 0."""
        devices = DevicePathMap({VOLUME1: "E:\\", VOLUME10: "F:\\"})

        assert devices.to_dos(VOLUME10 + r"\x") == r"F:\x"
        assert devices.to_dos(VOLUME1 + r"\x") == r"E:\x"

    def test_ignores_non_device_targets_and_empty_mounts(self) -> None:
        r"""SUBST targets (\??\...) and empty mounts are not devices to map."""
        devices = DevicePathMap.build({"S:": r"\??\C:\work", "Q:": VOLUME3}, [])
        empty = DevicePathMap({VOLUME1: ""})

        assert len(devices) == 1
        assert devices.to_dos(VOLUME3 + r"\a") == r"Q:\a"
        assert len(empty) == 0

    def test_first_drive_letter_wins_for_shared_device(self) -> None:
        """A device reachable from two letters uses the alphabetically first."""
        devices = DevicePathMap.build({"Z:": VOLUME3, "C:": VOLUME3}, [])

        assert devices.to_dos(VOLUME3 + r"\a") == r"C:\a"

    def test_volume_without_mounts_is_skipped(self) -> None:
        """A volume with no mount path adds nothing."""
        devices = DevicePathMap.build({}, [(VOLUME1, [])])

        assert len(devices) == 0
