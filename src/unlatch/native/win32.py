"""ctypes declarations for the Windows APIs Unlatch calls.

Every function gets explicit ``argtypes`` and ``restype`` so that handles and
pointers keep their full width on 64-bit Windows.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
import threading

from unlatch.exceptions import PlatformError

if sys.platform != "win32":  # pragma: no cover - guarded by callers
    raise PlatformError("unlatch.native requires Windows")

POINTER_SIZE = ctypes.sizeof(ctypes.c_void_p)

# Process access rights
PROCESS_DUP_HANDLE = 0x0040
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# DuplicateHandle options
DUPLICATE_CLOSE_SOURCE = 0x1
DUPLICATE_SAME_ACCESS = 0x2

# File and module constants
FILE_TYPE_DISK = 0x1
FILE_NAME_NORMALIZED = 0x0
VOLUME_NAME_DOS = 0x0
LIST_MODULES_ALL = 0x3
MAX_LONG_PATH = 32_768

# NtQuerySystemInformation
SYSTEM_EXTENDED_HANDLE_INFORMATION = 0x40
OBJECT_NAME_INFORMATION = 0x1
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
STATUS_SUCCESS = 0x0
STATUS_INFO_LENGTH_MISMATCH = 0xC0000004

# ShellExecute
SW_SHOWNORMAL = 1
SHELL_EXECUTE_SUCCESS_MIN = 32
ASFW_ANY = 0xFFFFFFFF


class Win32:
    """Typed handles to the system DLLs."""

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    # kernel32
    OpenProcess = kernel32.OpenProcess
    OpenProcess.argtypes = (
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.DWORD,
    )
    OpenProcess.restype = ctypes.wintypes.HANDLE

    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = (ctypes.wintypes.HANDLE,)
    CloseHandle.restype = ctypes.wintypes.BOOL

    GetCurrentProcess = kernel32.GetCurrentProcess
    GetCurrentProcess.argtypes = ()
    GetCurrentProcess.restype = ctypes.wintypes.HANDLE

    DuplicateHandle = kernel32.DuplicateHandle
    DuplicateHandle.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(ctypes.wintypes.HANDLE),
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.DWORD,
    )
    DuplicateHandle.restype = ctypes.wintypes.BOOL

    GetFileType = kernel32.GetFileType
    GetFileType.argtypes = (ctypes.wintypes.HANDLE,)
    GetFileType.restype = ctypes.wintypes.DWORD

    GetFinalPathNameByHandleW = kernel32.GetFinalPathNameByHandleW
    GetFinalPathNameByHandleW.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
    )
    GetFinalPathNameByHandleW.restype = ctypes.wintypes.DWORD

    QueryFullProcessImageNameW = kernel32.QueryFullProcessImageNameW
    QueryFullProcessImageNameW.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.LPWSTR,
        ctypes.POINTER(ctypes.wintypes.DWORD),
    )
    QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL

    EnumProcessModulesEx = kernel32.K32EnumProcessModulesEx
    EnumProcessModulesEx.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(ctypes.wintypes.HMODULE),
        ctypes.wintypes.DWORD,
        ctypes.POINTER(ctypes.wintypes.DWORD),
        ctypes.wintypes.DWORD,
    )
    EnumProcessModulesEx.restype = ctypes.wintypes.BOOL

    GetModuleFileNameExW = kernel32.K32GetModuleFileNameExW
    GetModuleFileNameExW.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.HMODULE,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
    )
    GetModuleFileNameExW.restype = ctypes.wintypes.DWORD

    # ntdll
    NtQuerySystemInformation = ntdll.NtQuerySystemInformation
    NtQuerySystemInformation.argtypes = (
        ctypes.wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.wintypes.ULONG,
        ctypes.POINTER(ctypes.wintypes.ULONG),
    )
    NtQuerySystemInformation.restype = ctypes.wintypes.ULONG

    # shell32
    IsUserAnAdmin = shell32.IsUserAnAdmin
    IsUserAnAdmin.argtypes = ()
    IsUserAnAdmin.restype = ctypes.wintypes.BOOL

    ShellExecuteW = shell32.ShellExecuteW
    ShellExecuteW.argtypes = (
        ctypes.wintypes.HWND,
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.LPCWSTR,
        ctypes.c_int,
    )
    ShellExecuteW.restype = ctypes.c_void_p

    # user32
    AllowSetForegroundWindow = user32.AllowSetForegroundWindow
    AllowSetForegroundWindow.argtypes = (ctypes.wintypes.DWORD,)
    AllowSetForegroundWindow.restype = ctypes.wintypes.BOOL

    # Object names and volumes
    NtQueryObject = ntdll.NtQueryObject
    NtQueryObject.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.wintypes.ULONG,
        ctypes.POINTER(ctypes.wintypes.ULONG),
    )
    NtQueryObject.restype = ctypes.wintypes.ULONG

    QueryDosDeviceW = kernel32.QueryDosDeviceW
    QueryDosDeviceW.argtypes = (
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
    )
    QueryDosDeviceW.restype = ctypes.wintypes.DWORD

    FindFirstVolumeW = kernel32.FindFirstVolumeW
    FindFirstVolumeW.argtypes = (ctypes.wintypes.LPWSTR, ctypes.wintypes.DWORD)
    FindFirstVolumeW.restype = ctypes.wintypes.HANDLE

    FindNextVolumeW = kernel32.FindNextVolumeW
    FindNextVolumeW.argtypes = (
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
    )
    FindNextVolumeW.restype = ctypes.wintypes.BOOL

    FindVolumeClose = kernel32.FindVolumeClose
    FindVolumeClose.argtypes = (ctypes.wintypes.HANDLE,)
    FindVolumeClose.restype = ctypes.wintypes.BOOL

    GetVolumePathNamesForVolumeNameW = kernel32.GetVolumePathNamesForVolumeNameW
    GetVolumePathNamesForVolumeNameW.argtypes = (
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(ctypes.wintypes.DWORD),
    )
    GetVolumePathNamesForVolumeNameW.restype = ctypes.wintypes.BOOL

    @staticmethod
    def last_error(context: str) -> PlatformError:
        """Build a PlatformError from the thread's last Windows error."""
        code = ctypes.get_last_error()
        return PlatformError(f"{context}: {ctypes.FormatError(code)} ({code})")


class ThreadBuffer(threading.local):
    """Long-path buffers that each thread gets its own copy of."""

    def __init__(self) -> None:
        self.buffer = ctypes.create_unicode_buffer(MAX_LONG_PATH)
        # OBJECT_NAME_INFORMATION: a UNICODE_STRING header plus up to 32 K chars
        self.object_buffer = ctypes.create_string_buffer(2 * MAX_LONG_PATH + 64)


class OwnedHandle:
    """A kernel handle closed when the context exits."""

    def __init__(self, value: int | None) -> None:
        self.value = value or 0

    def __bool__(self) -> bool:
        """True when the handle is valid."""
        return bool(self.value)

    def __enter__(self) -> OwnedHandle:
        """Enter the context."""
        return self

    def __exit__(self, *_: object) -> None:
        """Close the handle."""
        self.close()

    def close(self) -> None:
        """Close the handle once."""
        if self.value:
            Win32.CloseHandle(self.value)
            self.value = 0

    @classmethod
    def open_process(cls, pid: int, access: int) -> OwnedHandle:
        """Open a process; the result is falsy if access was denied."""
        return cls(Win32.OpenProcess(access, False, pid))  # noqa: FBT003 - Win32 BOOL
