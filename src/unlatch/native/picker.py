"""The Windows file picker, set up to add files and folders in one dialog.

Qt's file dialog cannot return files and folders together, and it lets the
picker refuse files that are in use, which are exactly the files Unlatch is
for. This drives ``IFileOpenDialog`` directly:

* ``FOS_SHAREAWARE`` and an ``OnShareViolation`` handler that accepts, so an
  open file such as ``pagefile.sys`` can be picked without a warning;
* multiple selection, and an extra **Add folder** button: it adds the
  selected folders, or the folder on show when nothing is selected, so one
  dialog adds files, folders, and folders whose contents cannot be listed
  (another user's profile, ``System Volume Information``). It is greyed out
  while a file is selected, or while a place with no file-system path (This
  PC, Libraries) is on show with nothing selected.

The selection is read from the dialog's folder view
(``IFolderView2::GetSelection``): ``IFileOpenDialog::GetSelectedItems``
reports only one item while the dialog is open.

The COM interfaces are called through their vtables with ctypes; the event
sink is a small COM object implemented in Python.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, override

from unlatch.exceptions import PlatformError

logger = logging.getLogger(__name__)

HRESULT = ctypes.c_long
S_OK = 0
E_NOINTERFACE = -2147467262  # 0x80004002
ERROR_CANCELLED_HRESULT = -2147023673  # HRESULT_FROM_WIN32(ERROR_CANCELLED)
CLSCTX_INPROC_SERVER = 0x1
SIGDN_FILESYSPATH = -2147123200  # 0x80058000
FDESVR_ACCEPT = 1
FOLDER_BUTTON_ID = 1001
FOLDER_BUTTON_LABEL = "Add folder"
CDCS_ENABLED_VISIBLE = 0x3
CDCS_VISIBLE = 0x2
SIATTRIBFLAGS_AND, SIATTRIBFLAGS_OR = 0x1, 0x2
SFGAO_STREAM = 0x0040_0000
SFGAO_FOLDER = 0x2000_0000
SFGAO_FILESYSTEM = 0x4000_0000

FOS_NOCHANGEDIR = 0x8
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
_CLOSE = 23
_GET_RESULTS = 27
_ADD_PUSH_BUTTON, _SET_CONTROL_STATE = 5, 14  # IFileDialogCustomize
_GET_DISPLAY_NAME = 5  # IShellItem
_ARRAY_ATTRIBUTES, _GET_COUNT, _GET_ITEM_AT = 6, 7, 8  # IShellItemArray
_QUERY_SERVICE = 3  # IServiceProvider
_SELECT_ITEM = 15  # IFolderView
_ITEM_COUNT = 7  # IFolderView
_GET_SELECTION = 32  # IFolderView2
SVGIO_ALLVIEW = 0x2
SVSI_SELECT = 0x1
SVSI_DESELECTOTHERS = 0x4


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
IID_SERVICE_PROVIDER = Guid.of("{6D5140C1-7436-11CE-8034-00AA006009FA}")
SID_FOLDER_VIEW = Guid.of("{CDE725B0-CCC9-4519-917E-325D72FAB4CE}")
IID_FOLDER_VIEW2 = Guid.of("{1AF3A467-214F-4298-908E-06B03E0B39F9}")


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

    def out_pointer(self, slot: int, *args: tuple[Any, object]) -> ComPointer | None:
        """Call a method whose last argument receives an interface; None on failure."""
        out = ctypes.c_void_p()
        types = [kind for kind, _value in args]
        values = [value for _kind, value in args]
        result = self.call(
            slot, (*types, ctypes.POINTER(ctypes.c_void_p)), *values, ctypes.byref(out)
        )
        if result < 0 or out.value is None:
            return None
        return ComPointer(out.value)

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


class ShellItems:
    """Read an ``IShellItemArray``."""

    def __init__(self, array: ComPointer) -> None:
        self._array = array

    def paths(self) -> list[str]:
        """File-system paths of the items that have one."""
        count = ctypes.c_ulong()
        self._array.check(
            _GET_COUNT, (ctypes.POINTER(ctypes.c_ulong),), ctypes.byref(count)
        )
        paths: list[str] = []
        for index in range(count.value):
            item = self._array.out_pointer(_GET_ITEM_AT, (ctypes.c_ulong, index))
            if item is None:
                continue
            try:
                path = item.item_path()
            finally:
                item.release()
            if path is not None:
                paths.append(path)
        return paths

    def all_folders(self) -> bool:
        """True when every item is a file-system folder (a .zip is not one)."""
        mask = SFGAO_FOLDER | SFGAO_FILESYSTEM
        every = self._attributes(SIATTRIBFLAGS_AND, mask)
        some_stream = self._attributes(SIATTRIBFLAGS_OR, SFGAO_STREAM)
        return every == mask and not some_stream

    def _attributes(self, combine: int, mask: int) -> int:
        """The items' attributes in ``mask``, combined with AND or OR."""
        value = ctypes.c_ulong()
        result = self._array.call(
            _ARRAY_ATTRIBUTES,
            (ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)),
            combine,
            mask,
            ctypes.byref(value),
        )
        return value.value & mask if result >= 0 else 0

    def release(self) -> None:
        """Release the array."""
        self._array.release()


class FolderView:
    """The dialog's folder view: what is selected, or the folder on show."""

    def __init__(self, view: ComPointer) -> None:
        self._view = view

    @classmethod
    def of(cls, dialog: ComPointer) -> FolderView | None:
        """The view of an open dialog, or None while it has none."""
        try:
            provider = dialog.query(IID_SERVICE_PROVIDER)
        except PlatformError:
            return None
        try:
            view = provider.out_pointer(
                _QUERY_SERVICE,
                (ctypes.POINTER(Guid), ctypes.byref(SID_FOLDER_VIEW)),
                (ctypes.POINTER(Guid), ctypes.byref(IID_FOLDER_VIEW2)),
            )
        finally:
            provider.release()
        return cls(view) if view is not None else None

    def chosen(self) -> ShellItems | None:
        """The selected items, or the folder on show when nothing is selected."""
        array = self._view.out_pointer(_GET_SELECTION, (ctypes.c_int, 1))
        return ShellItems(array) if array is not None else None

    def item_count(self) -> int:
        """How many items the view lists."""
        count = ctypes.c_int()
        result = self._view.call(
            _ITEM_COUNT,
            (ctypes.c_uint, ctypes.POINTER(ctypes.c_int)),
            SVGIO_ALLVIEW,
            ctypes.byref(count),
        )
        return count.value if result >= 0 else 0

    def select(self, index: int) -> None:
        """Add the item at ``index`` to the selection, as a click with Ctrl would."""
        self._view.check(
            _SELECT_ITEM, (ctypes.c_int, ctypes.c_uint), index, SVSI_SELECT
        )

    def clear_selection(self) -> None:
        """Select nothing."""
        self._view.check(
            _SELECT_ITEM, (ctypes.c_int, ctypes.c_uint), -1, SVSI_DESELECTOTHERS
        )

    def release(self) -> None:
        """Release the view."""
        self._view.release()


@dataclass
class DialogEvents:
    """The event sink: accepts in-use files and runs Add folder.

    ``before_add`` runs on the dialog's thread when Add folder is pressed,
    before the selection is read; tests use it to select items.
    """

    dialog: ComPointer
    before_add: Callable[[FolderView], None] | None = None
    chosen_folders: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Build both vtables; they must live as long as the dialog."""
        self._events_vtbl = _EventsVtbl(
            _QI(self._query),
            _REF(lambda _this: 1),
            _REF(lambda _this: 1),
            _ONE(lambda _this, _dlg: S_OK),
            _TWO(lambda _this, _dlg, _item: S_OK),
            _ONE(self._on_view_change),
            _ONE(self._on_view_change),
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

    def folder_button_allowed(self) -> bool:
        """Add folder applies: folders are selected, or a real folder is on show."""
        view = FolderView.of(self.dialog)
        if view is None:
            return False
        try:
            items = view.chosen()
        finally:
            view.release()
        if items is None:
            return False
        try:
            return items.all_folders()
        finally:
            items.release()

    def _on_view_change(self, _this: int, _dialog: int) -> int:
        """Grey Add folder out while it would not add a folder."""
        try:
            customize = self.dialog.query(IID_FILE_DIALOG_CUSTOMIZE)
        except PlatformError:
            return S_OK
        try:
            state = (
                CDCS_ENABLED_VISIBLE if self.folder_button_allowed() else CDCS_VISIBLE
            )
            customize.call(
                _SET_CONTROL_STATE,
                (ctypes.c_ulong, ctypes.c_uint),
                FOLDER_BUTTON_ID,
                state,
            )
        finally:
            customize.release()
        return S_OK

    def _on_button_clicked(self, _this: int, _custom: int, control: int) -> int:
        """Add folder: add the selected folders, or the one on show; then close."""
        if control != FOLDER_BUTTON_ID:
            return S_OK
        view = FolderView.of(self.dialog)
        if view is None:
            return S_OK
        try:
            if self.before_add is not None:
                self.before_add(view)
            items = view.chosen()
        finally:
            view.release()
        if items is None:
            return S_OK
        try:
            if items.all_folders():
                self.chosen_folders = items.paths()
        finally:
            items.release()
        if self.chosen_folders:
            self.dialog.call(_CLOSE, (HRESULT,), S_OK)
        return S_OK


class FilePicker:
    """Show the Windows file picker and return the chosen paths."""

    OPTIONS = (
        FOS_FORCEFILESYSTEM
        | FOS_PATHMUSTEXIST
        | FOS_SHAREAWARE
        | FOS_NOCHANGEDIR
        | FOS_ALLOWMULTISELECT
        | FOS_FILEMUSTEXIST
        | FOS_NOTESTFILECREATE
    )

    def __init__(
        self,
        title: str = "Add to Unlatch",
        before_add: Callable[[FolderView], None] | None = None,
    ) -> None:
        self._title = title
        self._before_add = before_add

    def pick(self, owner: int = 0) -> list[str]:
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
            return self._run(dialog, owner)
        finally:
            dialog.release()

    def _run(self, dialog: ComPointer, owner: int) -> list[str]:
        """Configure, show, and read the result."""
        dialog.check(_SET_OPTIONS, (ctypes.c_uint,), self.OPTIONS)
        dialog.check(_SET_TITLE, (ctypes.c_wchar_p,), self._title)
        dialog.check(_SET_OK_LABEL, (ctypes.c_wchar_p,), "Add")
        events = DialogEvents(dialog, self._before_add)
        customize = dialog.query(IID_FILE_DIALOG_CUSTOMIZE)
        try:
            customize.check(
                _ADD_PUSH_BUTTON,
                (ctypes.c_ulong, ctypes.c_wchar_p),
                FOLDER_BUTTON_ID,
                FOLDER_BUTTON_LABEL,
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
            shown = dialog.call(_SHOW, (ctypes.wintypes.HWND,), owner or None)
        finally:
            dialog.call(_UNADVISE, (ctypes.c_ulong,), cookie.value)
        if events.chosen_folders:
            return events.chosen_folders
        if shown < 0:
            return []
        array = dialog.out_pointer(_GET_RESULTS)
        if array is None:
            return []
        items = ShellItems(array)
        try:
            return items.paths()
        finally:
            items.release()
