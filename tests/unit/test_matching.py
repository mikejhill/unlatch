"""Tests for Windows path normalization and target matching."""

from __future__ import annotations

import pytest

from unlatch.core.matching import TargetMatcher, TargetSpec, WindowsPath
from unlatch.exceptions import TargetError
from unlatch.models import Target


class TestWindowsPathDisplay:
    """Tests for WindowsPath.display."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param(r"\\?\C:\Data\a.txt", r"C:\Data\a.txt", id="extended"),
            pytest.param(
                r"\\?\UNC\srv\share\a.txt", r"\\srv\share\a.txt", id="extended-unc"
            ),
            pytest.param(r"\??\C:\Data\a.txt", r"C:\Data\a.txt", id="nt-device"),
            pytest.param("C:/Data/sub/../a.txt", r"C:\Data\a.txt", id="slashes-dots"),
            pytest.param("C:", "C:\\", id="bare-drive"),
            pytest.param("C:\\", "C:\\", id="drive-root"),
            pytest.param(r"\\srv\share", r"\\srv\share", id="unc-root"),
            pytest.param("", "", id="empty"),
            pytest.param("C:\\a\\", r"C:\a", id="trailing-separator"),
            pytest.param(r"C:\a\\b", r"C:\a\b", id="doubled-separator"),
            pytest.param(r"C:\a\.", r"C:\a", id="trailing-dot"),
            pytest.param(r"C:\a.b\c", r"C:\a.b\c", id="dot-in-name"),
        ],
    )
    def test_display_normalizes_spelling(self, raw: str, expected: str) -> None:
        """Extended prefixes, forward slashes, and dot segments are removed."""
        result = WindowsPath.display(raw)

        assert result == expected, f"display({raw!r}) = {result!r}, want {expected!r}"


class TestWindowsPathKey:
    """Tests for WindowsPath.key."""

    def test_key_ignores_case_prefix_and_trailing_slash(self) -> None:
        """Different spellings of one folder share a key."""
        spellings = [r"C:\Data\Logs", "c:/data/logs/", "\\\\?\\C:\\DATA\\LOGS\\"]

        keys = {WindowsPath.key(path) for path in spellings}

        assert keys == {r"C:\DATA\LOGS"}, f"keys differ: {keys}"

    def test_key_uses_simple_per_character_upper_case(self) -> None:
        """Dotless i matches I, as on NTFS; sharp s keeps its length."""
        assert WindowsPath.key("C:\\\u0131") == WindowsPath.key("C:\\i")
        assert WindowsPath.key("C:\\stra\u00dfe") == "C:\\STRA\u00dfE"

    def test_key_of_drive_root_has_no_trailing_slash(self) -> None:
        """A drive root key is the bare drive, so children can walk up to it."""
        assert WindowsPath.key("C:\\") == "C:"


class TestWindowsPathIsAbsolute:
    """Tests for WindowsPath.is_absolute."""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            (r"C:\x", True),
            ("C:/x", True),
            (r"\\srv\share\x", True),
            ("C:x", False),
            (r"\x", False),
            ("x", False),
            ("", False),
        ],
    )
    def test_is_absolute(self, path: str, *, expected: bool) -> None:
        """Only drive-rooted and UNC paths are absolute."""
        assert WindowsPath.is_absolute(path) is expected, path


class TestTargetSpec:
    """Tests for TargetSpec."""

    def test_of_rejects_relative_path(self) -> None:
        """A relative target raises TargetError naming the path."""
        with pytest.raises(TargetError, match="must be absolute: 'docs'"):
            TargetSpec.of("docs", is_dir=True)

    def test_of_rejects_relative_alias(self) -> None:
        """A relative alias is rejected like a relative path."""
        with pytest.raises(TargetError, match="'other'"):
            TargetSpec.of(r"C:\a", is_dir=False, aliases=["other"])

    def test_of_displays_normalized_path(self) -> None:
        """The target keeps the normalized display path and kind."""
        result = TargetSpec.of("C:/Data/a.txt", is_dir=False)

        assert result.target == Target(r"C:\Data\a.txt", is_dir=False)

    def test_match_keys_include_aliases_without_duplicates(self) -> None:
        """Keys list the path and each distinct alias once."""
        result = TargetSpec.of(
            r"S:\a.txt", is_dir=False, aliases=[r"C:\real\a.txt", "s:/A.TXT"]
        )

        assert result.match_keys() == (r"S:\A.TXT", r"C:\REAL\A.TXT")


class TestTargetMatcher:
    """Tests for TargetMatcher."""

    def test_requires_a_target(self) -> None:
        """An empty target list is an error."""
        with pytest.raises(TargetError, match="At least one target"):
            TargetMatcher([])

    def test_file_target_matches_only_itself(self) -> None:
        """A file matches its own path in any case and nothing below it."""
        matcher = TargetMatcher([TargetSpec.of(r"C:\a\b.txt", is_dir=False)])

        assert matcher.match(r"\\?\C:\A\B.TXT") == Target(r"C:\a\b.txt", is_dir=False)
        assert matcher.match(r"C:\a\b.txt\c") is None
        assert matcher.match(r"C:\a") is None

    def test_folder_target_matches_itself_and_descendants(self) -> None:
        """A folder matches itself and anything at any depth inside it."""
        folder = Target(r"C:\a", is_dir=True)
        matcher = TargetMatcher([TargetSpec.of(r"C:\a", is_dir=True)])

        assert matcher.match(r"C:\a") == folder
        assert matcher.match(r"C:\a\x\y\z.txt") == folder

    def test_folder_target_does_not_match_sibling_with_shared_prefix(self) -> None:
        """A folder does not contain a sibling whose name starts the same."""
        matcher = TargetMatcher([TargetSpec.of(r"C:\a", is_dir=True)])

        assert matcher.match(r"C:\ab\file.txt") is None

    def test_file_target_does_not_contain_children(self) -> None:
        """A file target never matches paths below it, even with folders present."""
        matcher = TargetMatcher(
            [
                TargetSpec.of(r"C:\f.txt", is_dir=False),
                TargetSpec.of(r"D:\dir", is_dir=True),
            ]
        )

        assert matcher.match(r"C:\f.txt\stream") is None

    def test_drive_root_contains_everything_on_the_drive(self) -> None:
        """A drive root target matches any path on that drive only."""
        matcher = TargetMatcher([TargetSpec.of("C:\\", is_dir=True)])

        assert matcher.match(r"C:\deep\file.txt") is not None
        assert matcher.match(r"D:\file.txt") is None

    def test_alias_matches_target(self) -> None:
        """A path under an alias reports the user's spelling of the target."""
        target = TargetSpec.of(r"S:\proj", is_dir=True, aliases=[r"C:\real\proj"])
        matcher = TargetMatcher([target])

        assert matcher.match(r"C:\real\proj\x.txt") == target.target

    def test_empty_path_matches_nothing(self) -> None:
        """An empty candidate never matches."""
        matcher = TargetMatcher([TargetSpec.of("C:\\", is_dir=True)])

        assert matcher.match("") is None

    def test_nearest_folder_wins(self) -> None:
        """With nested folder targets, the innermost one is reported."""
        inner = TargetSpec.of(r"C:\a\b", is_dir=True)
        matcher = TargetMatcher([TargetSpec.of(r"C:\a", is_dir=True), inner])

        assert matcher.match(r"C:\a\b\c.txt") == inner.target

    def test_first_spec_wins_for_duplicate_paths(self) -> None:
        """When two specs share a path, the first one given is reported."""
        first = TargetSpec.of(r"C:\a", is_dir=True)
        matcher = TargetMatcher([first, TargetSpec.of("c:/A", is_dir=True)])

        assert matcher.match(r"C:\a\x") is first.target

    def test_targets_and_has_folders(self) -> None:
        """The matcher exposes its targets in order and whether any is a folder."""
        specs = [TargetSpec.of(r"C:\x.txt", is_dir=False)]
        files_only = TargetMatcher(specs)
        with_folder = TargetMatcher([*specs, TargetSpec.of(r"C:\d", is_dir=True)])

        assert files_only.targets == (Target(r"C:\x.txt", is_dir=False),)
        assert files_only.has_folders is False
        assert with_folder.has_folders is True

    @pytest.mark.parametrize(
        ("path", "is_dir", "expected"),
        [
            (r"C:\lib\core.DLL", False, True),
            (r"C:\app\tool.exe", False, True),
            (r"C:\notes.txt", False, False),
            (r"C:\noext", False, False),
            (r"C:\folder", True, True),
        ],
    )
    def test_could_hold_modules(
        self, path: str, *, is_dir: bool, expected: bool
    ) -> None:
        """Only image-like files and folders can be held as modules."""
        matcher = TargetMatcher([TargetSpec.of(path, is_dir=is_dir)])

        assert matcher.could_hold_modules() is expected
