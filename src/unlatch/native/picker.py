"""The Windows file picker, set up to add files and folders in one dialog.

Qt's file dialog cannot return files and folders together, and it lets the
picker refuse files that are in use, which are exactly the files Unlatch is
for. This drives ``IFileOpenDialog`` directly:

* ``FOS_SHAREAWARE`` and an ``OnShareViolation`` handler that accepts, so an
  open file such as ``pagefile.sys`` can be picked without a warning;
* multiple selection for files, and an extra **Add this folder** button that
  picks the folder being shown, so one dialog adds either.

The COM interfaces are called through their vtables with ctypes; the event
sink is a small COM object implemented in Python.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, override

from unlatch.exceptions import PlatformError
from unlatch.picking import PickMode

logger = logging.getLogger(__name__)

HRESULT = ctypes.c_long
S_OK = 0
E_NOINTERFACE = -2147467262  # 0x80004002
ERROR_CANCELLED_HRESULT = -2147023673  # HRESULT_FROM_WIN32(ERROR_CANCELLED)
CLSCTX_INPROC_SERVER = 0x1
SIGDN_FILESYSPATH = -2147123200  # 0x80058000
FDESVR_ACCEPT = 1
FOLDER_BUTTON_ID = 1001

FOS_NOCHANGEDIR = 0x8
FOS_PICKFOLDERS = 0x20
FOS_FORCEFILESYSTEM = 0x40
FOS_ALLOWMULTISELECT = 0x200
FOS_PATHMUSTEXIST = 0x800
FOS_FILEMUSTEXIST = 0x1000
FOS_SHAREAWARE = 0x4000
FOS_NOTESTFILECREATE = 0x10000

# Vtable slots (IUnknown takes 0-2)
_QUERY_INTERFACE, _RELEASE = 0, 2
_SHOW = 3
_ADVISE, _UNADVISE, _SET_OPTIONS = 7, 8, 9
_GET_FOLDER = 13
_SET_TITLE, _SET_OK_LABEL = 17, 18
_GET_RESULT = 20
_CLOSE = 23
_GET_RESULTS = 27
_ADD_PUSH_BUTTON = 5  # IFileDialogCustomize
_GET_DISPLAY_NAME = 5  # IShellItem
_GET_COUNT, _GET_ITEM_AT = 7, 8  # IShellItemArray


class Guid(ctypes.Structure):
    """A COM GUID."""

    _fields_ = (
        ("data1", ctypes.c_uint32),
        ("data2", ctypes.c_uint16),
        ("data3", ctypes.c_uint16),
        ("data4", ctypes.c_ubyte * 8),
    )

    @classmethod
    def of(cls, text: str) -> Guid:
        """Parse ``{xxxxxxxx-...}`` into a GUID."""
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)

    @override
    def __eq__(self, other: object) -> bool:
        """Compare by value."""
        return isinstance(other, Guid) and bytes(self) == bytes(other)

    @override
    def __hash__(self) -> int:
        """Hash by value."""
        return hash(bytes(self))


CLSID_FILE_OPEN_DIALOG = Guid.of("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}")
IID_UNKNOWN = Guid.of("{00000000-0000-0000-C000-000000000046}")
IID_FILE_OPEN_DIALOG = Guid.of("{D57C7288-D4AD-4768-BE02-9D969532D960}")
IID_FILE_DIALOG_EVENTS = Guid.of("{973510DB-7D7F-452B-8975-74A85828D354}")
IID_FILE_DIALOG_CONTROL_EVENTS = Guid.of("{36116642-D713-4B97-9B83-7484A9D00433}")
IID_FILE_DIALOG_CUSTOMIZE = Guid.of("{E6FDD21A-163F-4975-9C8C-A69F1BA37034}")


class ComPointer:
    """Call methods on a raw COM interface pointer by vtable slot."""

    def __init__(self, pointer: int) -> None:
        if not pointer:
            raise PlatformError("A COM call returned a null interface")
        self.pointer = pointer

    def call(self, slot: int, argtypes: Sequence[Any], *args: object) -> int:
        """Invoke vtable ``slot`` and return its HRESULT."""
        vtable = ctypes.cast(
            self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        prototype = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *argtypes)
        function = prototype(vtable[slot])
        return int(function(self.pointer, *args))

    def check(self, slot: int, argtypes: Sequence[Any], *args: object) -> None:
        """Invoke ``slot`` and raise on a failing HRESULT."""
        result = self.call(slot, argtypes, *args)
        if result < 0:
            raise PlatformError(
                f"COM call {slot} failed with {result & 0xFFFFFFFF:#010x}"
            )

    def query(self, iid: Guid) -> ComPointer:
        """QueryInterface for another interface of the same object."""
        out = ctypes.c_void_p()
        self.check(
            _QUERY_INTERFACE,
            (ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p)),
            ctypes.byref(iid),
            ctypes.byref(out),
        )
        return ComPointer(out.value or 0)

    def release(self) -> None:
        """Release this reference."""
        self.call(_RELEASE, ())

    def item_path(self) -> str | None:
        """For an IShellItem: its file-system path, or None if it has none."""
        name = ctypes.c_void_p()
        result = self.call(
            _GET_DISPLAY_NAME,
            (ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)),
            SIGDN_FILESYSPATH,
            ctypes.byref(name),
        )
        if result < 0 or name.value is None:
            return None
        try:
            return ctypes.wstring_at(name.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(name.value))


_QI = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p)
)
_REF = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_ONE = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p)
_TWO = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_SHARE = ctypes.WINFUNCTYPE(
    HRESULT,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_int),
)
_CONTROL = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)
_CONTROL_ITEM = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong
)
_CHECK = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
)


class _EventsVtbl(ctypes.Structure):
    """IFileDialogEvents."""

    _fields_ = (
        ("query_interface", _QI),
        ("add_ref", _REF),
        ("release", _REF),
        ("on_file_ok", _ONE),
        ("on_folder_changing", _TWO),
        ("on_folder_change", _ONE),
        ("on_selection_change", _ONE),
        ("on_share_violation", _SHARE),
        ("on_type_change", _ONE),
        ("on_overwrite", _SHARE),
    )


class _ControlVtbl(ctypes.Structure):
    """IFileDialogControlEvents."""

    _fields_ = (
        ("query_interface", _QI),
        ("add_ref", _REF),
        ("release", _REF),
        ("on_item_selected", _CONTROL_ITEM),
        ("on_button_clicked", _CONTROL),
        ("on_check_button_toggled", _CHECK),
        ("on_control_activating", _CONTROL),
    )


class _ComObject(ctypes.Structure):
    """A COM object: a pointer to its vtable."""

    _fields_ = (("vtable", ctypes.c_void_p),)


@dataclass
class DialogEvents:
    """The event sink: accepts in-use files and handles Add this folder."""

    dialog: ComPointer
    chosen_folder: str | None = None

    def __post_init__(self) -> None:
        """Build both vtables; they must live as long as the dialog."""
        self._events_vtbl = _EventsVtbl(
            _QI(self._query),
            _REF(lambda _this: 1),
            _REF(lambda _this: 1),
            _ONE(lambda _this, _dlg: S_OK),
            _TWO(lambda _this, _dlg, _item: S_OK),
            _ONE(lambda _this, _dlg: S_OK),
            _ONE(lambda _this, _dlg: S_OK),
            _SHARE(self._on_share_violation),
            _ONE(lambda _this, _dlg: S_OK),
            _SHARE(lambda _this, _dlg, _item, _response: S_OK),
        )
        self._control_vtbl = _ControlVtbl(
            _QI(self._query),
            _REF(lambda _this: 1),
            _REF(lambda _this: 1),
            _CONTROL_ITEM(lambda _this, _custom, _control, _item: S_OK),
            _CONTROL(self._on_button_clicked),
            _CHECK(lambda _this, _custom, _control, _checked: S_OK),
            _CONTROL(lambda _this, _custom, _control: S_OK),
        )
        self._events = _ComObject(ctypes.addressof(self._events_vtbl))
        self._control = _ComObject(ctypes.addressof(self._control_vtbl))

    @property
    def pointer(self) -> int:
        """The IFileDialogEvents pointer to pass to Advise."""
        return ctypes.addressof(self._events)

    def _query(
        self,
        _this: int,
        iid: ctypes._Pointer[Guid],
        out: ctypes._Pointer[ctypes.c_void_p],
    ) -> int:
        """QueryInterface over both interfaces this sink implements."""
        wanted = iid.contents
        if wanted in (IID_UNKNOWN, IID_FILE_DIALOG_EVENTS):
            out[0] = ctypes.addressof(self._events)
            return S_OK
        if wanted == IID_FILE_DIALOG_CONTROL_EVENTS:
            out[0] = ctypes.addressof(self._control)
            return S_OK
        out[0] = None
        return E_NOINTERFACE

    @staticmethod
    def _on_share_violation(
        _this: int, _dialog: int, _item: int, response: ctypes._Pointer[ctypes.c_int]
    ) -> int:
        """Accept files that are open elsewhere: they are why Unlatch exists."""
        response[0] = FDESVR_ACCEPT
        return S_OK

    def _on_button_clicked(self, _this: int, _custom: int, control: int) -> int:
        """Add this folder: pick the folder on show and close the dialog."""
        if control != FOLDER_BUTTON_ID:
            return S_OK
        folder = ctypes.c_void_p()
        if (
            self.dialog.call(
                _GET_FOLDER, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(folder)
            )
            >= 0
            and folder.value is not None
        ):
            item = ComPointer(folder.value)
            try:
                self.chosen_folder = item.item_path()
            finally:
                item.release()
        if self.chosen_folder is not None:
            self.dialog.call(_CLOSE, (HRESULT,), S_OK)
        return S_OK


class FilePicker:
    """Show the Windows file picker and return the chosen paths."""

    def __init__(self, title: str = "Add to Unlatch") -> None:
        self._title = title

    @staticmethod
    def options(mode: PickMode) -> int:
        """The FOS_* flags for a mode."""
        base = (
            FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_SHAREAWARE | FOS_NOCHANGEDIR
        )
        if mode is PickMode.FOLDER:
            return base | FOS_PICKFOLDERS
        return base | FOS_ALLOWMULTISELECT | FOS_FILEMUSTEXIST | FOS_NOTESTFILECREATE

    def pick(
        self,
        mode: PickMode,
        owner: int = 0,
        on_shown: Callable[[], None] | None = None,
    ) -> list[str]:
        """Show the picker owned by window ``owner``; [] if cancelled.

        Raises:
            PlatformError: The dialog could not be created.
        """
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx(None, 0x2)  # Apartment; already set up by Qt is fine
        raw = ctypes.c_void_p()
        result = ole32.CoCreateInstance(
            ctypes.byref(CLSID_FILE_OPEN_DIALOG),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_FILE_OPEN_DIALOG),
            ctypes.byref(raw),
        )
        if result < 0 or raw.value is None:
            raise PlatformError(f"Could not create the file picker ({result:#x})")
        dialog = ComPointer(raw.value)
        try:
            return self._run(dialog, mode, owner, on_shown)
        finally:
            dialog.release()

    def _run(
        self,
        dialog: ComPointer,
        mode: PickMode,
        owner: int,
        on_shown: Callable[[], None] | None,
    ) -> list[str]:
        """Configure, show, and read the result."""
        dialog.check(_SET_OPTIONS, (ctypes.c_uint,), self.options(mode))
        dialog.check(_SET_TITLE, (ctypes.c_wchar_p,), self._title)
        label = "Add folder" if mode is PickMode.FOLDER else "Add"
        dialog.check(_SET_OK_LABEL, (ctypes.c_wchar_p,), label)
        events = DialogEvents(dialog)
        if mode is PickMode.ANY:
            customize = dialog.query(IID_FILE_DIALOG_CUSTOMIZE)
            try:
                customize.check(
                    _ADD_PUSH_BUTTON,
                    (ctypes.c_ulong, ctypes.c_wchar_p),
                    FOLDER_BUTTON_ID,
                    "Add this folder",
                )
            finally:
                customize.release()
        cookie = ctypes.c_ulong()
        dialog.check(
            _ADVISE,
            (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)),
            events.pointer,
            ctypes.byref(cookie),
        )
        try:
            if on_shown is not None:
                on_shown()
            shown = dialog.call(_SHOW, (ctypes.wintypes.HWND,), owner or None)
        finally:
            dialog.call(_UNADVISE, (ctypes.c_ulong,), cookie.value)
        if events.chosen_folder is not None:
            return [events.chosen_folder]
        if shown < 0:
            return []
        return self._results(dialog, mode)

    @staticmethod
    def _results(dialog: ComPointer, mode: PickMode) -> list[str]:
        """Paths of every chosen item."""
        if mode is PickMode.FOLDER:
            item = ctypes.c_void_p()
            dialog.check(
                _GET_RESULT, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(item)
            )
            shell_item = ComPointer(item.value or 0)
            try:
                path = shell_item.item_path()
            finally:
                shell_item.release()
            return [path] if path is not None else []
        array = ctypes.c_void_p()
        dialog.check(
            _GET_RESULTS, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(array)
        )
        items = ComPointer(array.value or 0)
        paths: list[str] = []
        try:
            count = ctypes.c_ulong()
            items.check(
                _GET_COUNT, (ctypes.POINTER(ctypes.c_ulong),), ctypes.byref(count)
            )
            for index in range(count.value):
                item = ctypes.c_void_p()
                items.check(
                    _GET_ITEM_AT,
                    (ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p)),
                    index,
                    ctypes.byref(item),
                )
                shell_item = ComPointer(item.value or 0)
                try:
                    path = shell_item.item_path()
                finally:
                    shell_item.release()
                if path is not None:
                    paths.append(path)
        finally:
            items.release()
        return paths
