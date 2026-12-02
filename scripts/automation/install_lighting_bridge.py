"""One-time UAC setup for fixed RGB tasks; stores no password and changes no UAC settings."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile


def encode(command):
    return base64.b64encode(command.encode("utf-16-le")).decode("ascii")


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def main():
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    identity = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command",
                               "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
                              capture_output=True, check=True, timeout=10, creationflags=flags)
    sid = identity.stdout.decode("utf-8-sig").strip()
    source = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="nova-rgb-setup-") as temporary:
        stage = Path(temporary)
        for name in ("install_lighting_bridge.ps1", "set_gcc_lighting.ps1"):
            (stage / name).write_bytes((source / name).read_bytes())
        result_path = stage / "setup-result.json"
        result_path.write_text("", encoding="utf-8")
        child = ("& ([scriptblock]::Create([IO.File]::ReadAllText(" + quote(stage / 'install_lighting_bridge.ps1')
                 + "))) -SourceDirectory " + quote(stage) + " -UserSid " + quote(sid)
                 + " -SetupResult " + quote(result_path))
        arguments = f"@('-NoProfile','-NonInteractive','-WindowStyle','Hidden','-EncodedCommand','{encode(child)}')"
        launcher = ("$ErrorActionPreference='Stop'; $setupProcess=Start-Process -FilePath " + quote(powershell)
                    + " -Verb RunAs -WindowStyle Hidden -ArgumentList " + arguments + " -PassThru; "
                    + "if (-not $setupProcess.WaitForExit(120000)) { exit 124 }; exit $setupProcess.ExitCode")
        print("Approve the one-time Windows prompt to install Nova's three fixed RGB tasks.", flush=True)
        completed = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encode(launcher)],
                                   capture_output=True, timeout=135, creationflags=flags)
        raw = result_path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            raise SystemExit("RGB bridge setup was not approved or did not complete.")
        result = json.loads(raw)
        print(json.dumps(result, indent=2))
        if not result.get("ok"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
