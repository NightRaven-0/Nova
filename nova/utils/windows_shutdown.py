"""A hidden top-level window receives Windows shutdown after user32 is loaded.

Console CTRL_SHUTDOWN callbacks alone are insufficient in a process using user32.
Only WM_ENDSESSION commits a clean exit; a cancelled shutdown leaves Nova active.
"""
import ctypes
import os
import threading
from ctypes import wintypes


class ShutdownListener:
    def __init__(self, on_shutdown):
        self.on_shutdown = on_shutdown
        self.hwnd = None
        self._procedure = None

    def start(self):
        if os.name == "nt":
            threading.Thread(target=self._run, name="nova-shutdown", daemon=True).start()

    def _run(self):
        user = ctypes.windll.user32
        kernel = ctypes.windll.kernel32
        result_type = ctypes.c_ssize_t
        procedure_type = ctypes.WINFUNCTYPE(result_type, wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM)
        user.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user.DefWindowProcW.restype = result_type
        kernel.GetModuleHandleW.restype = wintypes.HINSTANCE
        user.DestroyWindow.argtypes = [wintypes.HWND]

        @procedure_type
        def procedure(hwnd, message, wparam, lparam):
            if message == 0x11:  # WM_QUERYENDSESSION: Windows may still cancel
                return 1
            if message == 0x16 and wparam:  # WM_ENDSESSION
                try:
                    self.on_shutdown()
                except Exception:
                    pass  # an unsuccessful checkpoint must retain the dirty marker
                return 0
            if message == 0x10:
                user.DestroyWindow(hwnd)
                return 0
            if message == 0x02:
                user.PostQuitMessage(0)
                return 0
            return user.DefWindowProcW(hwnd, message, wparam, lparam)

        self._procedure = procedure
        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", procedure_type),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
        name = f"NovaShutdown{os.getpid()}"
        instance = kernel.GetModuleHandleW(None)
        cls = WNDCLASS(lpfnWndProc=procedure, hInstance=instance, lpszClassName=name)
        user.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        if not user.RegisterClassW(ctypes.byref(cls)):
            return
        user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                        wintypes.HINSTANCE, ctypes.c_void_p]
        user.CreateWindowExW.restype = wintypes.HWND
        self.hwnd = user.CreateWindowExW(0, name, "Nova shutdown checkpoint", 0,
                                         0, 0, 0, 0, None, None, instance, None)
        if not self.hwnd:
            return
        message = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user.TranslateMessage(ctypes.byref(message))
            user.DispatchMessageW(ctypes.byref(message))

    def stop(self):
        if self.hwnd:
            ctypes.windll.user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            ctypes.windll.user32.PostMessageW(self.hwnd, 0x10, 0, 0)
