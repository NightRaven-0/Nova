"""Select the user's existing GCC RGB presets; never alter fan/voltage settings."""
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from nova.skills.registry import skill

PRESETS = {"white": (1, "white"), "aorus": (2, "aorus"), "lights off": (5, "off")}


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
    mode = " ".join((args.get("mode") or "").lower().split())
    mode = "lights off" if mode == "off" else mode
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
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-File", str(script),
                                 "-Mode", mode, "-GccDirectory", str(directory)],
                                capture_output=True, timeout=35,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        response = json.loads(result.stdout.decode("utf-8-sig").strip())
        return response["message"]
    except subprocess.TimeoutExpired:
        return "GCC didn't finish selecting the preset. Open RGB Fusion and try again; I haven't verified a lighting change."
    except (OSError, ValueError, KeyError):
        return "I couldn't control GCC. Open its RGB Fusion page and make sure Nova and GCC have the same Windows privilege level."
