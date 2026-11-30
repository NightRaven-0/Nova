"""Verified window controls and foreground activation without duplicate launches."""
import ctypes
import os
import sys
import time
from ctypes import wintypes
from nova.skills.registry import skill
from nova.utils.desktop import open_windows, window_info


def matching_windows(app):
    if app.lower() in {"", "it", "this", "this window", "current window", "the current window", "window", "app", "application"}:
        foreground = window_info()
        return [foreground] if foreground else []
    from nova.skills.apps import app_key, canonical_app, process_names_for_app, _PROCESS_APPS
    wanted = canonical_app(app)
    names = process_names_for_app(wanted)
    matches = []
    for window in open_windows(include_utilities=True):
        process = window.get("process", "").lower()
        if process == "explorer.exe" and window.get("title") == "Program Manager":
            continue
        alias = canonical_app(_PROCESS_APPS.get(process, ""))
        if process in names or (process and app_key(process) == app_key(wanted)) or (alias and alias == wanted):
            matches.append(window)
        elif process in {"", "applicationframehost.exe"} and app_key(window.get("title", "")) == app_key(wanted):
            # Limited process access or a hosted Windows app: exact title only.
            matches.append(window)
    return matches


def _desired_state(user, hwnd, action):
    if action == "minimize":
        return bool(user.IsIconic(hwnd))
    if action == "maximize":
        return bool(user.IsZoomed(hwnd)) and not user.IsIconic(hwnd)
    if action == "restore":
        return bool(user.IsWindowVisible(hwnd)) and not user.IsIconic(hwnd) and not user.IsZoomed(hwnd)
    return user.GetForegroundWindow() == hwnd


def _activate(user, hwnd):
    # Keep a maximized window maximized; only restore a window that is minimized.
    user.ShowWindowAsync(hwnd, 9 if user.IsIconic(hwnd) else 5)
    current_thread = ctypes.windll.kernel32.GetCurrentThreadId()
    foreground = user.GetForegroundWindow()
    foreground_thread = user.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = False
    try:
        if foreground_thread and foreground_thread != current_thread:
            attached = bool(user.AttachThreadInput(current_thread, foreground_thread, True))
        user.BringWindowToTop(hwnd)
        user.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user.AttachThreadInput(current_thread, foreground_thread, False)


def _act(window, action):
    current = window_info(window["hwnd"])
    if (current.get("pid") != window.get("pid")
            or current.get("process", "").lower() != window.get("process", "").lower()
            or current.get("pid") == os.getpid()):
        return False
    user = ctypes.windll.user32
    for name in ("IsIconic", "IsZoomed", "IsWindowVisible", "BringWindowToTop", "SetForegroundWindow"):
        getattr(user, name).argtypes = [wintypes.HWND]
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    if action == "close":
        user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        return bool(user.PostMessageW(window["hwnd"], 0x0010, 0, 0))
    if _desired_state(user, window["hwnd"], action):
        return True
    if action == "activate":
        _activate(user, window["hwnd"])
    else:
        command = {"minimize": 6, "maximize": 3, "restore": 9}[action]
        user.ShowWindowAsync(window["hwnd"], command)
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if _desired_state(user, window["hwnd"], action):
            return True
        time.sleep(.025)
    return False  # a queued Win32 request alone is not evidence of success


def activate_existing(app):
    windows = matching_windows(app)
    if not windows:
        return None
    if _act(windows[0], "activate"):
        return f"Brought {app} forward."
    return f"{app} is already open, but Windows didn't let me bring its window forward. I didn't launch another copy."


@skill(name="control_app_windows", description="Minimize, maximize, restore, or close an app's windows by app name. Current window targets the foreground window. Verifies minimize/maximize/restore. Close preserves unsaved-work prompts and never force-kills processes.",
       parameters={"type": "object", "properties": {"action": {"type": "string", "enum": ["minimize", "maximize", "close", "restore"]}, "app": {"type": "string"}}, "required": ["action"]},
       examples=["minimize task manager", "maximize brave", "close discord", "restore steam"])
def control_app_windows(args):
    action = (args.get("action") or "").lower()
    if action not in {"minimize", "maximize", "close", "restore"}:
        return "Choose minimize, maximize, close, or restore."
    if sys.platform != "win32":
        return "App window control is configured for Windows."
    app = (args.get("app") or "current window").strip()
    windows = matching_windows(app)
    if not windows:
        return f"I couldn't find an open window for {app}."
    changed = sum(bool(_act(window, action)) for window in windows)
    if not changed:
        return f"Windows didn't confirm the {action} request for {app}. The app may be elevated or have closed already."
    if action == "close":
        return f"Requested closing {changed} {app} window{'s' if changed != 1 else ''}. Any save prompt is still yours to answer."
    verb = {"minimize": "Minimized", "maximize": "Maximized", "restore": "Restored"}[action]
    return f"{verb} {changed} {app} window{'s' if changed != 1 else ''}."
