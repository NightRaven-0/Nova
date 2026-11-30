# skills/apps.py — launch desktop applications, safely.
#
# Security: the old version did subprocess.Popen(user_text, shell=True), which let
# a garbled/adversarial app name inject shell commands (e.g. "foo & del ..."). This
# version NEVER runs arbitrary text through a shell. It ShellExecutes an allowlisted
# URI, launches a PATH-resolved exe with shell=False, or ShellExecutes a REAL
# shortcut file we found in the Start Menu. The user's text is only ever used to
# *match* — never executed — so there is no injection surface.

import os
import re
import shutil
import subprocess
import sys

from nova.skills.registry import skill

# name -> (kind, target):
#   "uri" -> os.startfile (ShellExecute; the string is a protocol/URI, no cmdline)
#   "exe" -> resolved on PATH with shutil.which, launched with shell=False
_APPS = {
    "spotify": ("uri", "spotify:"),
    "steam": ("uri", "steam://open/main"),
    "settings": ("uri", "ms-settings:"),
    "camera": ("uri", "microsoft.windows.camera:"),
    "store": ("uri", "ms-windows-store:"),
    "explorer": ("exe", "explorer.exe"),
    "file explorer": ("exe", "explorer.exe"),
    "notepad": ("exe", "notepad.exe"),
    "calculator": ("exe", "calc.exe"),
    "calc": ("exe", "calc.exe"),
    "paint": ("exe", "mspaint.exe"),
    "task manager": ("exe", "taskmgr.exe"),
    "terminal": ("exe", "wt.exe"),
}

_PROCESS_APPS = {"brave.exe": "brave", "discord.exe": "discord", "steam.exe": "steam",
                 "code.exe": "visual studio code", "chrome.exe": "chrome", "msedge.exe": "edge",
                 "firefox.exe": "firefox", "spotify.exe": "spotify", "notepad.exe": "notepad",
                 "obs64.exe": "obs studio", "vlc.exe": "vlc", "telegram.exe": "telegram",
                 "taskmgr.exe": "task manager", "windowsterminal.exe": "terminal",
                 "calculatorapp.exe": "calculator", "calc.exe": "calculator",
                 "mspaint.exe": "paint", "paintapp.exe": "paint", "explorer.exe": "file explorer",
                 "systemsettings.exe": "settings", "gcc.exe": "gigabyte control center",
                 "youtube music.exe": "youtube music", "youtubemusic.exe": "youtube music"}


def app_key(value):
    return re.sub(r"[^a-z0-9]", "", value.lower().removesuffix(".exe"))


def canonical_app(value):
    value = value.strip().lower()
    aliases = {"taskmgr": "task manager", "taskmanager": "task manager",
               "fileexplorer": "file explorer", "explorer": "file explorer",
               "googlechrome": "chrome", "microsoftedge": "edge", "browser": "brave",
               "vscode": "visual studio code", "code": "visual studio code",
               "windowsterminal": "terminal", "calc": "calculator",
               "gcc": "gigabyte control center", "controlcenter": "gigabyte control center",
               "gigabytecontrolcenter": "gigabyte control center", "youtubemusic": "youtube music"}
    return aliases.get(app_key(value), value)


def process_names_for_app(app):
    app = canonical_app(app)
    names = {process for process, alias in _PROCESS_APPS.items() if canonical_app(alias) == app}
    for alias, (kind, target) in _APPS.items():
        if kind == "exe" and canonical_app(alias) == app:
            names.add(target.lower())
    names.add(app + ".exe")
    return names


def app_for_process(process):
    name = process.lower()
    if name in _PROCESS_APPS:
        return _PROCESS_APPS[name]
    stem = os.path.splitext(name)[0]
    return stem if stem and _find_shortcut(stem) else None


def is_running(app):
    import psutil
    names = process_names_for_app(app)
    return any((p.info["name"] or "").lower() in names for p in psutil.process_iter(["name"]))


def launch_apps(apps):
    return " ".join(f"{app} is already running." if is_running(app)
                    else open_application({"app": app}) for app in dict.fromkeys(apps))


@skill(name="launch_startup_apps", description="Launch the user's saved startup apps: Brave, Discord, Steam (configurable).",
       examples=["launch my startup apps", "open my usual apps"])
def launch_startup_apps(_args):
    from nova.config import STARTUP_APPS
    return launch_apps(STARTUP_APPS)


def resume_session():
    from nova.utils.session import get_session
    session = get_session()
    if not session or not session.previous:
        return "There's no saved recovery session to resume."
    apps = session.recovery_apps()
    if not apps:
        return "The last session has no apps I can safely resolve to installed applications."
    reply = launch_apps(apps)
    # Keep failed apps available for a retry.
    if "Couldn't" not in reply and "couldn't" not in reply:
        session.discard_recovery()
    return reply


def _start_menu_dirs():
    dirs = []
    for var in ("APPDATA", "ProgramData"):
        base = os.environ.get(var)
        if base:
            dirs.append(os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs"))
    return dirs


def _find_shortcut(app: str):
    """Best-matching Start Menu shortcut (.lnk/.url) for `app`, or None.
    This is how we reach installed apps that aren't on PATH — Steam, Discord,
    YouTube Music, Epic, games, etc. all put a shortcut here."""
    best = None
    for root in _start_menu_dirs():
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if not f.lower().endswith((".lnk", ".url")):
                    continue
                stem = os.path.splitext(f)[0].lower()
                if stem == app:
                    return os.path.join(dirpath, f)  # exact match wins immediately
                if app in stem or stem in app:
                    cand = os.path.join(dirpath, f)
                    if best is None or len(stem) < best[0]:
                        best = (len(stem), cand)  # prefer the closest-length name
    return best[1] if best else None


@skill(
    name="open_application",
    description=(
        "Open an installed Windows app, bringing its existing window forward when available. "
        "Launch a new process only if no window exists — e.g. steam, "
        "discord, spotify, youtube music, epic games, obs, notepad, calculator, "
        "task manager, settings. Use this (not the website tool) whenever the user "
        "names an app they have installed; it resolves apps via Start Menu shortcuts."
    ),
    parameters={
        "type": "object",
        "properties": {"app": {"type": "string", "description": "Name of the application."}},
        "required": ["app"],
    },
    examples=["open steam", "launch discord", "open youtube music", "open task manager"],
)
def open_application(args: dict) -> str:
    app = canonical_app(args.get("app") or "")
    if not app:
        return "No application given."
    if not sys.platform.startswith("win"):
        return "Application launching is only set up for Windows right now."

    # Reuse the existing UI. A failed foreground request must not create duplicates.
    if not args.get("new_window", False):
        from nova.skills.windows import activate_existing
        existing = activate_existing(app)
        if existing is not None:
            return existing

    entry = _APPS.get(app)

    # 1) Allowlisted URI app — safe ShellExecute, never a shell command line.
    if entry and entry[0] == "uri":
        try:
            os.startfile(entry[1])
            return f"Opening {app}."
        except Exception as e:
            return f"Couldn't open {app}: {e}"

    # 2) Known executable resolvable on PATH — launch with NO shell.
    exe = entry[1] if entry else app
    path = shutil.which(exe)
    if not path and entry and entry[0] == "exe":
        candidate = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", exe)
        if os.path.isfile(candidate):
            path = candidate
    if path:
        try:
            subprocess.Popen([path])
            return f"Opening {app}."
        except Exception as e:
            return f"Couldn't open {app}: {e}"

    # 3) General case: find the app's Start Menu shortcut and ShellExecute it.
    lnk = _find_shortcut(app)
    if lnk:
        try:
            os.startfile(lnk)  # launches the real .lnk/.url we located — no injection
            return f"Opening {app}."
        except Exception as e:
            return f"Couldn't open {app}: {e}"

    return f"I couldn't find an app called '{app}'. Is it installed?"
