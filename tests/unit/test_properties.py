"""Property tests: invariants that must hold for any generated input."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from unlatch.core.handle_table import HandleEntry, HandleTable
from unlatch.core.matching import TargetMatcher, TargetSpec, WindowsPath

segment = st.text(
    alphabet=st.characters(
        categories=["L", "N"], include_characters="-_ ", max_codepoint=0x2FF
    ),
    min_size=1,
    max_size=8,
).filter(lambda text: text.strip(" ") == text)
segments = st.lists(segment, min_size=1, max_size=5)
drive = st.sampled_from("CDEZ")

entry = st.builds(
    HandleEntry,
    object_address=st.integers(0, 2**64 - 1),
    pid=st.integers(0, 2**32 - 1),
    handle=st.integers(0, 2**32 - 1),
    access=st.integers(0, 2**32 - 1),
    type_index=st.integers(0, 2**16 - 1),
)


def windows_path(letter: str, parts: list[str]) -> str:
    """Join a drive letter and segments into an absolute path."""
    return f"{letter}:\\" + "\\".join(parts)


class TestMatchingProperties:
    """Invariants of path keys and folder matching."""

    @given(drive, segments)
    def test_key_is_idempotent(self, letter: str, parts: list[str]) -> None:
        """Normalizing a key's own spelling gives the same key."""
        key = WindowsPath.key(windows_path(letter, parts))

        assert WindowsPath.key(key) == key

    @given(drive, segments)
    def test_spelling_variants_share_a_key(self, letter: str, parts: list[str]) -> None:
        """Case, slashes, trailing separators, and prefixes never change the key."""
        path = windows_path(letter, parts)
        upper = "".join(c.upper() if len(c.upper()) == 1 else c for c in path)
        variant = "\\\\?\\" + upper.replace("\\", "/") + "/"

        assert WindowsPath.key(variant) == WindowsPath.key(path)

    @given(drive, segments, segments)
    def test_folder_contains_every_descendant(
        self, letter: str, folder: list[str], rest: list[str]
    ) -> None:
        """Any path below a folder target matches that folder."""
        root = windows_path(letter, folder)
        matcher = TargetMatcher([TargetSpec.of(root, is_dir=True)])

        assert matcher.match(windows_path(letter, folder + rest)) is not None

    @given(drive, segments, segment)
    def test_folder_excludes_extended_sibling_names(
        self, letter: str, folder: list[str], suffix: str
    ) -> None:
        """A sibling whose name merely starts with the folder's name never matches."""
        root = windows_path(letter, folder)
        matcher = TargetMatcher([TargetSpec.of(root, is_dir=True)])

        assert matcher.match(root + suffix + "\\file") is None

    @given(drive, segments, segments)
    def test_file_never_contains_anything(
        self, letter: str, parts: list[str], rest: list[str]
    ) -> None:
        """A file target matches only itself."""
        path = windows_path(letter, parts)
        matcher = TargetMatcher([TargetSpec.of(path, is_dir=False)])

        assert matcher.match(windows_path(letter, parts + rest)) is None
        assert matcher.match(path) is not None


class TestHandleTableProperties:
    """Invariants of the handle table codec."""

    @given(st.lists(entry, max_size=50))
    def test_round_trip(self, entries: list[HandleEntry]) -> None:
        """Encoding then parsing returns the same entries."""
        table = HandleTable()

        assert list(table.parse(table.encode(entries))) == entries

    @given(st.lists(entry, max_size=50), st.integers(0, 2**16 - 1))
    def test_select_equals_filter(
        self, entries: list[HandleEntry], wanted: int
    ) -> None:
        """Column selection returns exactly the entries a plain filter would."""
        table = HandleTable()

        result = table.select(table.encode(entries), wanted)

        assert result == [item for item in entries if item.type_index == wanted]

    @given(st.lists(entry, min_size=1, max_size=50), st.data())
    def test_type_index_of_any_present_handle(
        self, entries: list[HandleEntry], data: st.DataObject
    ) -> None:
        """Any (pid, handle) in the table reports the first such entry's type."""
        table = HandleTable()
        chosen = data.draw(st.sampled_from(entries))
        first = next(
            item
            for item in entries
            if (item.pid, item.handle) == (chosen.pid, chosen.handle)
        )

        result = table.type_index_of(table.encode(entries), chosen.pid, chosen.handle)

        assert result == first.type_index
