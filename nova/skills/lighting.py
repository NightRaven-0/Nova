"""Select the user's existing GCC RGB presets; never alter fan/voltage settings."""
import json
import base64
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from nova.skills.registry import skill
from nova.utils.lighting_bridge import run_preset

PRESETS = {"white": (1, "white"), "aorus": (2, "aorus"), "lights off": (5, "off")}
ALIASES = {"1": "white", "one": "white", "2": "aorus", "two": "aorus", "too": "aorus", "5": "lights off", "five": "lights off",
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


@skill(name="set_light_mode", description="Change PC lighting through GIGABYTE Control Center using verified saved RGB presets: preset 1 is white, preset 2 is aorus, preset 5 is off. Selects saved RGB profiles only, verifies the active preset, then minimizes GCC automatically. May request Windows UAC approval if GCC runs as administrator.",
       parameters={"type": "object", "properties": {"mode": {"type": "string", "enum": ["white", "aorus", "lights off"]}}, "required": ["mode"]},
       examples=["preset 1", "preset 2", "preset 5", "change light mode to white", "change light mode to aorus", "lights off"])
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
        response = run_preset(mode)
        if response is not None:
            _record_result(mode, response)
            return response["message"] if response["ok"] else f"GCC lighting failed: {response['message']}"
        # Run the trusted local adapter as a command block; avoid relying on a
        # machine-specific .ps1 file association or script execution policy.
        # Encode only a small loader. Encoding the entire adapter exceeds
        # Windows' 32,767-character command-line limit (WinError 206).
        command = _adapter_command(script, mode, directory)
        encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded],
                                capture_output=True, timeout=35,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = result.stdout.decode("utf-8-sig", errors="replace").strip()
        if not raw:
            error = result.stderr.decode("utf-8", errors="replace").strip()[:500]
            _record_result(mode, {"ok": False, "message": error or "The GCC adapter returned no result."})
            return f"GCC lighting failed: {error or 'the adapter returned no result.'}"
        # Windows PowerShell can emit incidental host output before our JSON.
        try:
            response = json.loads(raw)
        except json.JSONDecodeError:
            response = json.loads(raw.splitlines()[-1])
        if not isinstance(response, dict) or not isinstance(response.get("ok"), bool) or not isinstance(response.get("message"), str):
            raise ValueError(f"Invalid GCC adapter response: {raw[:500]}")
        if (not response["ok"] and response.get("stage") == "check GCC privileges"
                and os.getenv("GCC_ALLOW_ELEVATION", "1").lower() in {"1", "true", "yes", "on"}):
            response = _elevated_adapter(powershell, script, mode, directory)
        _record_result(mode, response)
        return response["message"] if response["ok"] else f"GCC lighting failed at {response.get('stage', 'select preset')}: {response['message']}"
    except subprocess.TimeoutExpired:
        _record_result(mode, {"ok": False, "stage": "adapter timeout", "message": "GCC adapter exceeded 35 seconds."})
        return "GCC didn't finish selecting the preset. Open RGB Fusion and try again; I haven't verified a lighting change."
    except (OSError, ValueError, KeyError) as exc:
        _record_result(mode, {"ok": False, "stage": "run adapter", "message": str(exc)[:1000]})
        return f"GCC lighting failed: {exc}"


def _adapter_command(script, mode, directory):
    script_path = str(script).replace("'", "''")
    return ("& ([scriptblock]::Create([IO.File]::ReadAllText('" + script_path
            + "'))) -Mode '" + mode + "' -GccDirectory '"
            + str(directory).replace("'", "''") + "'")


def _elevated_adapter(powershell, script, mode, directory):
    """Request UAC for this one RGB operation; install no privileged service/task."""
    from nova.utils.cli import print_status
    print_status("GCC needs administrator access. Approve the Windows prompt to select the RGB preset.")
    with tempfile.TemporaryDirectory(prefix="nova-rgb-") as temporary:
        result_path = Path(temporary) / "result.json"
        # Create the handoff as the caller so its ownership/permissions survive
        # the elevated write and the normal Nova process can read and remove it.
        result_path.write_text("", encoding="utf-8")
        # Elevated tokens may not see mapped drives such as the project's Z:.
        # Stage the trusted adapter on the local drive before requesting UAC.
        local_script = Path(temporary) / "adapter.ps1"
        local_script.write_bytes(script.read_bytes())
        child = _adapter_command(local_script, mode, directory) + " -ResultPath '" + str(result_path).replace("'", "''") + "'"
        encoded = base64.b64encode(child.encode("utf-16-le")).decode("ascii")
        executable = str(powershell).replace("'", "''")
        launcher = (
            "$ErrorActionPreference='Stop'; "
            f"$rgbProcess = Start-Process -FilePath '{executable}' -Verb RunAs -WindowStyle Hidden "
            f"-ArgumentList @('-NoProfile','-NonInteractive','-WindowStyle','Hidden','-STA','-EncodedCommand','{encoded}') -PassThru; "
            "if (-not $rgbProcess.WaitForExit(90000)) { exit 124 }"
        )
        encoded_launcher = base64.b64encode(launcher.encode("utf-16-le")).decode("ascii")
        try:
            result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_launcher],
                                    capture_output=True, timeout=100,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return {"ok": False, "stage": "Windows elevation", "message": "The Windows administrator prompt timed out. Try the preset again and approve it."}
        raw = result_path.read_text(encoding="utf-8-sig")
        if raw.strip():
            response = json.loads(raw)
            if isinstance(response, dict) and isinstance(response.get("ok"), bool) and isinstance(response.get("message"), str):
                return response
            raise ValueError("The elevated RGB helper returned an invalid result.")
        return {"ok": False, "stage": "Windows elevation", "message":
                "The RGB helper was not approved or did not finish. Try again and approve the Windows administrator prompt."}


def _record_result(mode, response):
    import time
    from nova.config import PROJECT_ROOT
    from nova.utils.state import atomic_json
    try:
        atomic_json(PROJECT_ROOT / "data" / "lighting-last-result.json", {"mode": mode, "time": time.time(), **response})
    except OSError:
        pass
