# skills/system.py — system power and clock.

import os
import sys
import time
from datetime import datetime

from nova.skills.registry import skill


_PENDING_POWER_ACTION = None
_CONFIRM_WINDOW_S = 15.0


def _request_confirmation(action: str) -> str:
    """Require a second, separate utterance for consequential power actions."""
    global _PENDING_POWER_ACTION
    _PENDING_POWER_ACTION = (action, time.monotonic() + _CONFIRM_WINDOW_S)
    return f"To confirm, say 'confirm {action}' within {_CONFIRM_WINDOW_S:.0f} seconds."


def confirm_power_action(action: str) -> str:
    """Execute a pending action; only the deterministic voice router calls this."""
    global _PENDING_POWER_ACTION
    pending = _PENDING_POWER_ACTION
    _PENDING_POWER_ACTION = None
    if not pending or pending[0] != action or time.monotonic() > pending[1]:
        return "There is no active power request to confirm."
    from nova.brain.gpt_llm import flush_memory
    from nova.utils.session import get_session
    flush_memory()
    if get_session():
        get_session().checkpoint()
        get_session().event("power_requested", action=action)
    if action == "sleep":
        import ctypes
        ctypes.WinDLL("powrprof.dll").SetSuspendState(False, True, False)
        return "Putting the PC to sleep."
    if action == "shutdown":
        os.system("shutdown /s /t 15")
        return "Shutting down in 15 seconds. Say cancel to stop."
    if action == "restart":
        os.system("shutdown /r /t 15")
        return "Restarting in 15 seconds. Say cancel to stop."
    return "That power action is not available."


@skill(
    name="power_control",
    description="Control system power on Windows. Use only when the user clearly asks.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "lock", "cancel"]}
        },
        "required": ["action"],
    },
    examples=["lock my pc", "put the computer to sleep", "shut down the computer"],
)
def power_control(args: dict) -> str:
    action = (args.get("action") or "").strip().lower()
    if not sys.platform.startswith("win"):
        return "Power control is only set up for Windows right now."
    if action in ("shutdown", "restart", "sleep"):
        return _request_confirmation(action)
    if action == "lock":
        os.system("rundll32.exe user32.dll,LockWorkStation")
        return "Locking the PC."
    if action in ("cancel", "abort"):
        global _PENDING_POWER_ACTION
        _PENDING_POWER_ACTION = None
        os.system("shutdown /a")
        return "Cancelled the pending power action."
    return f"Unknown power action: {action}"


@skill(
    name="get_current_time",
    description="Get the current local date and time.",
    parameters={"type": "object", "properties": {}},
    examples=["what time is it", "what's the date"],
)
def get_current_time(_args: dict) -> str:
    now = datetime.now()
    return "It is " + now.strftime("%I:%M %p on %A, %B %d").lstrip("0")
