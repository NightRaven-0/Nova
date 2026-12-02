"""Checked Windows power APIs. Importing this module never changes power state."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess


@contextmanager
def shutdown_privilege():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_ATTRIBUTES * 1)]

    token = wintypes.HANDLE()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
    security.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
                                              wintypes.DWORD, ctypes.POINTER(TOKEN_PRIVILEGES), ctypes.POINTER(wintypes.DWORD)]
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x20 | 0x8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    previous = TOKEN_PRIVILEGES()
    changed = False
    try:
        requested = TOKEN_PRIVILEGES()
        requested.PrivilegeCount = 1
        if not security.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(requested.Privileges[0].Luid)):
            raise ctypes.WinError(ctypes.get_last_error())
        requested.Privileges[0].Attributes = 2  # SE_PRIVILEGE_ENABLED
        returned = wintypes.DWORD()
        ctypes.set_last_error(0)
        ok = security.AdjustTokenPrivileges(token, False, ctypes.byref(requested), ctypes.sizeof(previous),
                                            ctypes.byref(previous), ctypes.byref(returned))
        error = ctypes.get_last_error()
        if not ok or error:
            raise ctypes.WinError(error)
        changed = True
        yield
    finally:
        if changed:
            security.AdjustTokenPrivileges(token, False, ctypes.byref(previous), 0, None, None)
        kernel.CloseHandle(token)


def execute(action):
    if os.name != "nt":
        raise OSError("Windows power control is unavailable on this platform.")
    if action == "sleep":
        with shutdown_privilege():
            power = ctypes.WinDLL("powrprof", use_last_error=True)
            power.SetSuspendState.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
            power.SetSuspendState.restype = ctypes.c_ubyte
            if not power.SetSuspendState(False, False, False):
                raise ctypes.WinError(ctypes.get_last_error())
        return
    if action in {"shutdown", "restart"}:
        executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/shutdown.exe"
        # Nova owns the cancellable countdown. A positive Windows /t timeout
        # implies /f, which would force-close applications with unsaved work.
        result = subprocess.run([str(executable), "/s" if action == "shutdown" else "/r", "/t", "0"],
                                capture_output=True, timeout=10,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            detail = (result.stderr or result.stdout).decode(errors="replace").strip()
            raise OSError(f"Windows rejected {action}: {detail or result.returncode}")
        return
    if action == "lock":
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.LockWorkStation.restype = wintypes.BOOL
        if not user.LockWorkStation():
            raise ctypes.WinError(ctypes.get_last_error())
        return
    raise ValueError("Unknown power action.")
