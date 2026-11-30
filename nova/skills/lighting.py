"""Select the user's existing GCC RGB presets; never alter fan/voltage settings."""
import json
import base64
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from nova.skills.registry import skill

PRESETS = {"white": (1, "white"), "aorus": (2, "aorus"), "lights off": (5, "off")}
ALIASES = {"1": "white", "one": "white", "2": "aorus", "two": "aorus", "5": "lights off", "five": "lights off",
           "off": "lights off", "aurous": "aorus", "aurus": "aorus", "eoris": "aorus", "oris": "aorus"}


def resolve_mode(value):
    import re
    value = " ".join(str(value or "").lower().split())
    value = re.sub(r"^(?:preset|profile)(?: number)?\s*#?\s*", "", value)
    return ALIASES.get(value, value)


def preset_metadata(directory, mode):
    """GCC stores zero-based keys, whereas its UI numbers presets from one."""
    number, label = PRESETS[mode]
    root = ET.parse(Path(directory) / "RGBMotherboard" / "index.xml").getroot()
    matches = [item for item in root.findall("ICFileInfoIndex")
               if item.findtext("KeyIndex") == str(number - 1)
               and (item.findtext("Description") or "").casefold() == label]
    if len(matches) != 1:
        raise ValueError(f"Expected preset {number} named {label!r}; GCC's saved profiles differ.")
    return {"number": number, "name": label, "key": number - 1}


@skill(name="set_light_mode", description="Change PC lighting through GIGABYTE Control Center: white is preset 1, aorus preset 2, lights off is preset 5 named off. Selects saved RGB profiles only.",
       parameters={"type": "object", "properties": {"mode": {"type": "string", "enum": ["white", "aorus", "lights off"]}}, "required": ["mode"]},
       examples=["change light mode to white", "change light mode to aorus", "lights off"])
def set_light_mode(args):
    mode = resolve_mode(args.get("mode") or args.get("preset"))
    if mode not in PRESETS:
        return "Choose white, aorus, or lights off."
    if sys.platform != "win32":
        return "GIGABYTE lighting control is configured for Windows."
    directory = Path(os.getenv("GCC_DIRECTORY", r"C:\Program Files\GIGABYTE\Control Center"))
    try:
        preset_metadata(directory, mode)
    except (OSError, ValueError, ET.ParseError) as exc:
        return f"I couldn't verify that GCC preset: {exc}"
    from nova.config import PROJECT_ROOT
    script = PROJECT_ROOT / "scripts" / "automation" / "set_gcc_lighting.ps1"
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        # Run the trusted local adapter as a command block; avoid relying on a
        # machine-specific .ps1 file association or script execution policy.
        command = "& {\n" + script.read_text(encoding="utf-8") + "\n} -Mode '" + mode + "' -GccDirectory '" + str(directory).replace("'", "''") + "'"
        encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded],
                                capture_output=True, timeout=35,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = result.stdout.decode("utf-8-sig").strip()
        if not raw:
            error = result.stderr.decode("utf-8", errors="replace").strip()[:500]
            _record_result(mode, {"ok": False, "message": error or "The GCC adapter returned no result."})
            return f"GCC lighting failed: {error or 'the adapter returned no result.'}"
        response = json.loads(raw)
        _record_result(mode, response)
        return response["message"]
    except subprocess.TimeoutExpired:
        return "GCC didn't finish selecting the preset. Open RGB Fusion and try again; I haven't verified a lighting change."
    except (OSError, ValueError, KeyError):
        return "I couldn't control GCC. Open its RGB Fusion page and make sure Nova and GCC have the same Windows privilege level."


def _record_result(mode, response):
    import time
    from nova.config import PROJECT_ROOT
    from nova.utils.state import atomic_json
    try:
        atomic_json(PROJECT_ROOT / "data" / "lighting-last-result.json", {"mode": mode, "time": time.time(), **response})
    except OSError:
        pass
