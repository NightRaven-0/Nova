"""Run the three fixed, administrator-installed RGB tasks without per-command UAC."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time

BRIDGE_ROOT = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Nova RGB Bridge"
_KEYS = {"white": "white", "aorus": "aorus", "lights off": "off"}


def _read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def run_preset(mode):
    """None means not installed; otherwise return an actual execution receipt."""
    if mode not in _KEYS:
        return {"ok": False, "message": "Unknown RGB preset.", "stage": "lighting bridge"}
    manifest_path = BRIDGE_ROOT / "installation.json"
    if not manifest_path.is_file():
        return None
    manifest = _read_json(manifest_path)
    if not manifest or manifest.get("protocol") != 1:
        return {"ok": False, "message": "The RGB bridge installation is invalid. Run its setup again.", "stage": "lighting bridge"}
    task = (manifest.get("tasks") or {}).get(mode)
    sid = manifest.get("user_sid", "")
    number = {"white": 1, "aorus": 2, "lights off": 5}[mode]
    if not re.fullmatch(r"S-1-(?:\d+-)*\d+", sid) or task != f"Nova RGB {sid} preset {number}":
        return {"ok": False, "message": "The RGB bridge task configuration is invalid.", "stage": "lighting bridge"}
    path = BRIDGE_ROOT / "status" / f"{_KEYS[mode]}.json"
    previous = _read_json(path) or {}
    schtasks = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/schtasks.exe"
    try:
        result = subprocess.run([str(schtasks), "/Run", "/TN", task], capture_output=True,
                                timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "message": f"Couldn't start the installed RGB helper: {exc}", "stage": "lighting bridge"}
    if result.returncode:
        return {"ok": False, "message": "Windows refused to start the RGB task. Run the RGB bridge setup again.", "stage": "lighting bridge"}
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        response = _read_json(path)
        if response and response.get("run_id") != previous.get("run_id"):
            if (re.fullmatch(r"[0-9a-f]{32}", str(response.get("run_id", "")))
                    and response.get("mode") == mode
                    and isinstance(response.get("ok"), bool)
                    and isinstance(response.get("message"), str)):
                return {**response, "via": "scheduled bridge"}
        time.sleep(.2)
    return {"ok": False, "stage": "lighting bridge timeout", "message":
            "The RGB helper didn't return a new result. I haven't verified a lighting change."}
