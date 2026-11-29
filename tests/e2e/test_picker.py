"""End-to-end tests: the native Windows picker, driven from another thread."""

from __future__ import annotations

import ctypes
import getpass
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from unlatch.native.picker import FilePicker, FolderView

TITLE = "Add to Unlatch (test)"
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_SETTEXT = 0x000C
BM_CLICK = 0x00F5
IDOK = 1
ICACLS = str(
    Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "icacls.exe"
)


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


def run_picker(
    drive: Callable[[int], None],
    before_add: Callable[[FolderView], None] | None = None,
) -> list[str]:
    """Show the picker while ``drive`` operates its window from another thread."""
    errors: list[Exception] = []

    def driver() -> None:
        try:
            drive(Windows.wait_for(TITLE))
        except Exception as err:  # noqa: BLE001 - reported to the test below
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
    result = FilePicker(TITLE, before_add).pick()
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


def folder_button(dialog: int) -> int:
    """The Add folder button."""
    button = Windows.find(dialog, lambda w: Windows.text_of(w) == "Add folder")
    assert button, "the Add folder button was not found"
    return button


def open_folder_then(
    path: Path, *steps: Callable[[int], None]
) -> Callable[[int], None]:
    """Show ``path`` in the dialog, then run each step."""

    def drive(dialog: int) -> None:
        type_name_and_accept(str(path))(dialog)
        time.sleep(1.0)  # Enter on a folder opens it
        for step in steps:
            step(dialog)

    return drive


def press_add_folder(dialog: int) -> None:
    """Click Add folder."""
    Windows.user32.PostMessageW(folder_button(dialog), BM_CLICK, None, None)


def select_all(view: FolderView) -> None:
    """Select every item the view lists."""
    for index in range(view.item_count()):
        view.select(index)


class TestFilePicker:
    """The picker against the real Windows dialog."""

    def test_cancel_returns_nothing(self) -> None:
        """Closing the dialog adds nothing."""
        result = run_picker(
            lambda dialog: Windows.user32.PostMessageW(dialog, WM_CLOSE, None, None)
        )

        assert result == []

    def test_file_in_use_is_accepted_without_warning(self) -> None:
        """A file another program has open (the page file) is picked silently."""
        page_file = Path("C:/pagefile.sys")
        if not page_file.exists():
            pytest.skip("this machine has no page file on C:")

        result = run_picker(type_name_and_accept(str(page_file)))

        assert [p.casefold() for p in result] == [r"c:\pagefile.sys"]

    def test_add_folder_with_nothing_selected_adds_the_folder_on_show(
        self, tmp_path: Path
    ) -> None:
        """Add folder adds the folder being shown when nothing is selected."""
        result = run_picker(open_folder_then(tmp_path, press_add_folder))

        assert [p.casefold() for p in result] == [str(tmp_path).casefold()]

    def test_add_folder_adds_every_selected_folder(self, tmp_path: Path) -> None:
        """Several selected folders are added together."""
        for name in ("alpha", "beta"):
            (tmp_path / name).mkdir()

        result = run_picker(open_folder_then(tmp_path, press_add_folder), select_all)

        assert sorted(p.casefold() for p in result) == [
            str(tmp_path / "alpha").casefold(),
            str(tmp_path / "beta").casefold(),
        ]

    def test_add_folder_adds_a_folder_that_cannot_be_listed(
        self, tmp_path: Path
    ) -> None:
        """A folder you may not open is added by selecting it from its parent."""
        locked = tmp_path / "locked"
        locked.mkdir()
        user = getpass.getuser()
        subprocess.run(
            [ICACLS, str(locked), "/deny", f"{user}:(RD)"],
            check=True,
            capture_output=True,
        )
        try:
            with pytest.raises(PermissionError):
                list(locked.iterdir())

            result = run_picker(
                open_folder_then(tmp_path, press_add_folder), select_all
            )
        finally:
            subprocess.run(
                [ICACLS, str(locked), "/remove:d", user],
                check=True,
                capture_output=True,
            )

        assert [p.casefold() for p in result] == [str(locked).casefold()]

    def test_add_folder_is_greyed_out_while_a_file_is_selected(
        self, tmp_path: Path
    ) -> None:
        """A selection with a file in it disables Add folder and adds nothing."""
        (tmp_path / "alpha").mkdir()
        (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
        enabled: list[bool] = []

        def check_then_close(dialog: int) -> None:
            time.sleep(0.5)
            enabled.append(bool(Windows.user32.IsWindowEnabled(folder_button(dialog))))
            Windows.user32.PostMessageW(dialog, WM_CLOSE, None, None)

        result = run_picker(
            open_folder_then(tmp_path, press_add_folder, check_then_close), select_all
        )

        assert result == []
        assert enabled == [False]

    def test_add_folder_is_greyed_out_on_this_pc(self) -> None:
        """This PC with nothing selected has no folder path: Add folder is off."""
        enabled: list[bool] = []

        def check_then_close(dialog: int) -> None:
            time.sleep(0.5)
            enabled.append(bool(Windows.user32.IsWindowEnabled(folder_button(dialog))))
            Windows.user32.PostMessageW(dialog, WM_CLOSE, None, None)

        result = run_picker(
            open_folder_then(
                Path("shell:MyComputerFolder"), press_add_folder, check_then_close
            ),
            FolderView.clear_selection,
        )

        assert result == []
        assert enabled == [False]

    def test_options_allow_several_items_and_open_files(self) -> None:
        """The picker is share-aware and takes several items."""
        assert FilePicker.OPTIONS & 0x4000, "FOS_SHAREAWARE"
        assert FilePicker.OPTIONS & 0x200, "FOS_ALLOWMULTISELECT"
        assert not FilePicker.OPTIONS & 0x20, "files and folders, not folders only"
