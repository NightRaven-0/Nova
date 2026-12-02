# skills/system.py — system power and clock.

import os
import sys
import time
from datetime import datetime

from nova.skills.registry import skill


def confirm_power_action(action: str = None, code: str = "") -> str:
    """Execute a pending action; only the deterministic voice router calls this."""
    from nova.utils.power import controller
    return controller.confirm(action, code)


@skill(
    name="power_control",
    description="Request Windows sleep, shutdown, or restart only on an explicit user request. Requires a separately spoken one-time four-digit confirmation code. Shutdown/restart then wait 60 seconds unless the user explicitly says now. Cancellation is immediate. Never confirm on the user's behalf.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "lock", "cancel", "status"]},
            "now": {"type": "boolean", "description": "Skip the countdown only when the user explicitly says now; confirmation is still required."},
            "delay_seconds": {"type": "number", "description": "An explicitly requested shutdown/restart timer in seconds. Default 60."}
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
        from nova.utils.power import controller
        delay = args.get("delay_seconds")
        if delay is not None:
            try:
                delay = float(delay)
                if not 1 <= delay <= 86400:
                    raise ValueError()
            except (TypeError, ValueError):
                return "Choose a shutdown timer between 1 second and 24 hours, or say shutdown now."
        return controller.request(action, immediate=args.get("now") is True, delay_s=delay)
    if action == "lock":
        from nova.utils.windows_power import execute
        try:
            execute("lock")
            return "Locking the PC."
        except OSError as exc:
            return f"Windows couldn't lock the PC: {exc}"
    if action in ("cancel", "abort"):
        from nova.utils.power import controller
        return controller.cancel()
    if action == "status":
        from nova.utils.power import controller
        return controller.status()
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
