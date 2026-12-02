"""Request administrator access once at startup, before loading audio or the brain."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys


def is_admin():
    return os.name == "nt" and bool(ctypes.windll.shell32.IsUserAnAdmin())


def _local_path(path):
    """Resolve SUBST/network drives that an elevated token may not inherit."""
    path = str(Path(path).resolve())
    drive, tail = os.path.splitdrive(path)
    if not drive or drive.startswith("\\"):
        return path
    buffer = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.kernel32.QueryDosDeviceW(drive, buffer, len(buffer)):
        target = buffer.value
        if target.startswith("\\??\\UNC\\"):
            return "\\\\" + target[8:] + tail
        if target.startswith("\\??\\"):
            return target[4:] + tail
    size = wintypes.DWORD(32768)
    universal = ctypes.create_string_buffer(size.value)
    if ctypes.windll.mpr.WNetGetUniversalNameW(path, 1, universal, ctypes.byref(size)) == 0:
        return ctypes.cast(universal, ctypes.POINTER(wintypes.LPWSTR)).contents.value
    return path


def launch_elevated(root, arguments):
    root = Path(root)
    executable = root / ".venv/Scripts" / ("python.exe" if "--no-overlay" in arguments else "pythonw.exe")
    if not executable.is_file():
        executable = Path(sys.executable)
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class SHELLEXECUTEINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    info = SHELLEXECUTEINFO()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100  # keep process handle; complete ShellExecute before returning
    info.lpVerb = "runas"
    info.lpFile = _local_path(executable)
    info.lpParameters = subprocess.list2cmdline(["-m", "nova", *arguments])
    info.lpDirectory = _local_path(root)
    info.nShow = 5 if "--no-overlay" in arguments else 0
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFO)]
    shell.ShellExecuteExW.restype = wintypes.BOOL
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    if info.hProcess:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(info.hProcess)


def elevate_on_start(root, arguments, enabled=True):
    """True means the elevated child owns startup and this process must exit."""
    if os.name != "nt" or not enabled or "--no-admin" in arguments or is_admin():
        return False
    launch_elevated(root, arguments)
    return True
