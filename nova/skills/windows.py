"""Minimize, restore, or request a normal close of desktop app windows."""
import ctypes
import os
import re
import sys
from ctypes import wintypes
from nova.skills.registry import skill
from nova.utils.desktop import open_windows, window_info


def _key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower().removesuffix(".exe"))


def matching_windows(app):
    if app.lower() in {"", "it", "this", "this window", "current window", "the current window", "window", "app", "application"}:
        foreground = window_info()
        return [foreground] if foreground else []
    from nova.skills.apps import _PROCESS_APPS
    wanted = _key(app)
    aliases = {"browser": "brave", "code": "visualstudiocode", "vscode": "visualstudiocode",
               "googlechrome": "chrome", "microsoftedge": "edge", "terminal": "windowsterminal",
               "gcc": "gigabytecontrolcenter", "controlcenter": "gigabytecontrolcenter"}
    wanted = aliases.get(wanted, wanted)
    matches = []
    for window in open_windows():
        process = window.get("process", "").lower()
        process_name = _key(process)
        alias = _key(_PROCESS_APPS.get(process, ""))
        if process == "gcc.exe":
            alias = "gigabytecontrolcenter"
        if wanted and wanted in {process_name, alias}:
            matches.append(window)
    return matches


def _act(window, action):
    # Check identity immediately before sending a window message; handles can be reused.
    current = window_info(window["hwnd"])
    if current.get("pid") != window.get("pid") or current.get("process") != window.get("process"):
        return False
    if current.get("pid") == os.getpid():
        return False
    user = ctypes.windll.user32
    if action == "close":
        user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        return bool(user.PostMessageW(window["hwnd"], 0x0010, 0, 0))  # WM_CLOSE, never terminate()
    user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    return bool(user.ShowWindowAsync(window["hwnd"], 6 if action == "minimize" else 9))


@skill(name="control_app_windows", description="Minimize, restore, or close an app's open windows by app name. 'current window' targets the foreground window. Close uses the normal close button behavior, preserving unsaved-work prompts; never force-kills processes.",
       parameters={"type": "object", "properties": {"action": {"type": "string", "enum": ["minimize", "close", "restore"]}, "app": {"type": "string"}}, "required": ["action"]},
       examples=["minimize brave", "close discord", "restore steam", "minimize this window"])
def control_app_windows(args):
    action = (args.get("action") or "").lower()
    if action not in {"minimize", "close", "restore"}:
        return "Choose minimize, close, or restore."
    if sys.platform != "win32":
        return "App window control is configured for Windows."
    app = (args.get("app") or "current window").strip()
    windows = matching_windows(app)
    if not windows:
        return f"I couldn't find an open window for {app}."
    changed = sum(bool(_act(window, action)) for window in windows)
    if not changed:
        return f"Windows didn't accept the {action} request for {app}. The app may be elevated or have closed already."
    if action == "close":
        return f"Requested closing {changed} {app} window{'s' if changed != 1 else ''}. Any save prompt is still yours to answer."
    return f"{'Minimized' if action == 'minimize' else 'Restored'} {changed} {app} window{'s' if changed != 1 else ''}."
