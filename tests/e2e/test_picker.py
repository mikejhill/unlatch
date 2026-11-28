"""End-to-end tests: the native Windows picker, driven from another thread."""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from unlatch.native.picker import FilePicker
from unlatch.picking import PickMode

TITLE = "Add to Unlatch (test)"
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_SETTEXT = 0x000C
BM_CLICK = 0x00F5
IDOK = 1


class Windows:
    """Find and poke the dialog's windows with user32."""

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
    user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = (
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
    )
    user32.SendMessageW.argtypes = (
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    )
    user32.PostMessageW.argtypes = (
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    )

    @classmethod
    def wait_for(cls, title: str, timeout: float = 20.0) -> int:
        """The top-level window with ``title``, once it is ready."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            window = cls.user32.FindWindowW(None, title)
            if window:
                time.sleep(0.8)  # let the dialog finish creating its controls
                return int(window)
            time.sleep(0.05)
        raise TimeoutError(title)

    @classmethod
    def find(cls, parent: int, match: Callable[[int], bool]) -> int:
        """Depth-first search for a child window."""
        child = None
        while True:
            child = cls.user32.FindWindowExW(parent, child, None, None)
            if not child:
                return 0
            if match(int(child)):
                return int(child)
            deeper = cls.find(int(child), match)
            if deeper:
                return deeper

    @classmethod
    def text_of(cls, window: int) -> str:
        """A window's text."""
        buffer = ctypes.create_unicode_buffer(256)
        cls.user32.GetWindowTextW(ctypes.c_void_p(window), buffer, 256)
        return str(buffer.value)

    @classmethod
    def class_of(cls, window: int) -> str:
        """A window's class name."""
        buffer = ctypes.create_unicode_buffer(256)
        cls.user32.GetClassNameW(ctypes.c_void_p(window), buffer, 256)
        return str(buffer.value)


def run_picker(mode: PickMode, drive: Callable[[int], None]) -> list[str]:
    """Show the picker while ``drive`` operates its window from another thread."""
    errors: list[BaseException] = []

    def driver() -> None:
        try:
            drive(Windows.wait_for(TITLE))
        except BaseException as err:  # noqa: BLE001 - reported to the test below
            errors.append(err)
        # Never leave a dialog open: close it if the steps did not
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            window = Windows.user32.FindWindowW(None, TITLE)
            if not window:
                return
            time.sleep(0.2)
        errors.append(TimeoutError("the dialog did not close"))
        Windows.user32.PostMessageW(
            Windows.user32.FindWindowW(None, TITLE), WM_CLOSE, None, None
        )

    thread = threading.Thread(target=driver, daemon=True)
    thread.start()
    result = FilePicker(TITLE).pick(mode)
    thread.join(10)
    if errors:
        raise errors[0]
    return result


def type_name_and_accept(path: str) -> Callable[[int], None]:
    """A driver that types ``path`` into the file name box and presses Add."""

    def drive(dialog: int) -> None:
        edit = Windows.find(dialog, lambda w: Windows.class_of(w) == "Edit")
        assert edit, "the file name box was not found"
        Windows.user32.SendMessageW(edit, WM_SETTEXT, None, ctypes.c_wchar_p(path))
        Windows.user32.PostMessageW(dialog, WM_COMMAND, ctypes.c_void_p(IDOK), None)

    return drive


class TestFilePicker:
    """The picker against the real Windows dialog."""

    def test_cancel_returns_nothing(self) -> None:
        """Closing the dialog adds nothing."""
        result = run_picker(
            PickMode.ANY,
            lambda dialog: Windows.user32.PostMessageW(dialog, WM_CLOSE, None, None),
        )

        assert result == []

    def test_file_in_use_is_accepted_without_warning(self) -> None:
        """A file another program has open (the page file) is picked silently."""
        page_file = Path("C:/pagefile.sys")
        if not page_file.exists():
            pytest.skip("this machine has no page file on C:")

        result = run_picker(PickMode.ANY, type_name_and_accept(str(page_file)))

        assert [p.casefold() for p in result] == [r"c:\pagefile.sys"]

    def test_add_this_folder_picks_the_folder_on_show(self, tmp_path: Path) -> None:
        """The Add this folder button adds the folder the dialog is showing."""

        def drive(dialog: int) -> None:
            edit = Windows.find(dialog, lambda w: Windows.class_of(w) == "Edit")
            Windows.user32.SendMessageW(
                edit, WM_SETTEXT, None, ctypes.c_wchar_p(str(tmp_path))
            )
            Windows.user32.PostMessageW(dialog, WM_COMMAND, ctypes.c_void_p(IDOK), None)
            time.sleep(1.0)  # Enter on a folder opens it
            button = Windows.find(
                dialog, lambda w: Windows.text_of(w) == "Add this folder"
            )
            assert button, "the Add this folder button was not found"
            Windows.user32.PostMessageW(button, BM_CLICK, None, None)

        result = run_picker(PickMode.ANY, drive)

        assert [p.casefold() for p in result] == [str(tmp_path).casefold()]

    def test_folder_mode_returns_the_folder(self, tmp_path: Path) -> None:
        """Add folder picks exactly one folder."""

        def drive(dialog: int) -> None:
            # Entering a path opens that folder; accepting again selects it
            type_name_and_accept(str(tmp_path))(dialog)
            time.sleep(1.0)
            Windows.user32.PostMessageW(dialog, WM_COMMAND, ctypes.c_void_p(IDOK), None)

        result = run_picker(PickMode.FOLDER, drive)

        assert [p.casefold() for p in result] == [str(tmp_path).casefold()]

    def test_options_match_each_mode(self) -> None:
        """Every mode is share-aware; only folder mode picks folders."""
        any_mode = FilePicker.options(PickMode.ANY)
        folder_mode = FilePicker.options(PickMode.FOLDER)

        assert any_mode & 0x4000, "FOS_SHAREAWARE"
        assert folder_mode & 0x4000, "FOS_SHAREAWARE"
        assert any_mode & 0x200, "FOS_ALLOWMULTISELECT"
        assert folder_mode & 0x20, "FOS_PICKFOLDERS"
        assert not any_mode & 0x20
