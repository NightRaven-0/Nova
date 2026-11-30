"""Local window metadata and accessibility text. No screenshots are persisted."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes


def window_info(hwnd=None):
    if sys.platform != "win32":
        return {}
    import psutil
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    hwnd = hwnd or user.GetForegroundWindow()
    if not hwnd:
        return {}
    title = ctypes.create_unicode_buffer(user.GetWindowTextLengthW(hwnd) + 1)
    user.GetWindowTextW(hwnd, title, len(title))
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        process = psutil.Process(pid.value)
        name = process.name()
    except (psutil.Error, OSError):
        name = ""
    try:
        executable = psutil.Process(pid.value).exe()
    except (psutil.Error, OSError):
        executable = ""  # querying an elevated app's executable must not erase its name
    return {"hwnd": int(hwnd), "pid": pid.value, "title": title.value,
            "process": name, "executable": executable}


def open_windows(include_utilities=False):
    if sys.platform != "win32":
        return []
    user = ctypes.windll.user32
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def collect(hwnd, _):
        if user.IsWindowVisible(hwnd):
            info = window_info(hwnd)
            if info.get("title") and (include_utilities or info.get("process", "").lower() not in {
                "explorer.exe", "applicationframehost.exe", "textinputhost.exe",
                "searchhost.exe", "shellexperiencehost.exe", "python.exe", "pythonw.exe",
            }):
                windows.append(info)
        return True

    user.EnumWindows(collect, 0)
    return windows


def _powershell(script):
    executable = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                              "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    result = subprocess.run([executable, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                            capture_output=True, timeout=5,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("Windows accessibility is unavailable for this window.")
    return result.stdout.decode("utf-8-sig").strip()


def accessibility_text(hwnd):
    if sys.platform != "win32" or not hwnd:
        return ""
    script = """
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]HWND)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$items = [System.Collections.Generic.List[string]]::new()
$budget = [Diagnostics.Stopwatch]::StartNew()
function Visit($node, $depth) {
 if ($null -eq $node -or $depth -gt 12 -or $items.Count -ge 150 -or $budget.ElapsedMilliseconds -gt 1800) { return }
 try {
  if ($node.Current.IsPassword -or $node.Current.IsOffscreen) { return }
  $name = $node.Current.Name
  if ($name) { $items.Add($name.Substring(0, [Math]::Min(400, $name.Length))) }
  $child = $walker.GetFirstChild($node)
  while ($null -ne $child -and $items.Count -lt 150 -and $budget.ElapsedMilliseconds -lt 1800) {
   Visit $child ($depth + 1)
   $child = $walker.GetNextSibling($child)
  }
 } catch {}
}
Visit $root 0
($items | Select-Object -Unique) -join "`n"
""".replace("HWND", str(int(hwnd)))
    try:
        return _powershell(script)[:8000]
    except (OSError, subprocess.TimeoutExpired, RuntimeError):
        return ""


def focused_editor():
    """Prove the current input is a non-password editable field."""
    script = """
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
$e = [System.Windows.Automation.AutomationElement]::FocusedElement
if ($null -eq $e -or $e.Current.IsPassword -or -not $e.Current.IsEnabled) { exit 1 }
$value = $null
$p = $null
$editable = $e.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit
if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) {
 $editable = $editable -and -not $p.Current.IsReadOnly
 $value = $p.Current.Value
} elseif ($editable -and $e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) {
 $value = $p.DocumentRange.GetText(10000)
}
if (-not $editable -or $null -eq $value) { exit 1 }
@{id=($e.GetRuntimeId() -join '.'); value=$value; name=$e.Current.Name} | ConvertTo-Json -Compress
"""
    try:
        return json.loads(_powershell(script))
    except (ValueError, OSError, subprocess.TimeoutExpired, RuntimeError):
        return None
