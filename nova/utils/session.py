"""Crash recovery: dirty-on-start, periodic window snapshots, clean checkpoints."""
from __future__ import annotations

import atexit
import ctypes
import json
import os
import threading
import time
from pathlib import Path

from nova.config import SESSION_PATH, SESSION_SNAPSHOT_S
from nova.utils.state import atomic_json


class SessionJournal:
    def __init__(self, path=SESSION_PATH, snapshot=None):
        self.path = Path(path)
        self.events = self.path.with_suffix(".jsonl")
        self.snapshot = snapshot or self._snapshot
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.state = {}
        self.previous = None
        self._flush = lambda: None
        self._handler = None
        self._shutdown_listener = None
        self.offer_until = 0.0

    @staticmethod
    def _snapshot():
        from nova.utils.desktop import open_windows
        return open_windows()

    def event(self, kind, **details):
        with self._lock:
            self.events.parent.mkdir(parents=True, exist_ok=True)
            # Bound the local event log; recovery itself lives in the checkpoint.
            if self.events.exists() and self.events.stat().st_size > 2_000_000:
                self.events.replace(self.events.with_suffix(".previous.jsonl"))
            with self.events.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"time": time.time(), "event": kind, **details}) + "\n")
                stream.flush()

    def start(self, flush=None):
        self._flush = flush or self._flush
        try:
            old = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        if old.get("pid") and not old.get("clean_exit", True):
            import psutil
            try:
                other = psutil.Process(old["pid"])
                if abs(other.create_time() - old.get("process_started", 0)) < 1:
                    raise RuntimeError("Another Nova session is already running.")
            except psutil.Error:
                pass
        # Carry an unanswered recovery offer across repeated restarts.
        self.previous = old.get("recovery") or (old if old and not old.get("clean_exit", True) else None)
        import psutil
        self.state = {"version": 1, "pid": os.getpid(), "process_started": psutil.Process().create_time(),
                      "started": time.time(), "clean_exit": False, "windows": [],
                      "recovery": self.previous}
        from nova.utils.elevation import is_admin
        self.state["elevated"] = is_admin()
        self.checkpoint()
        self.event("started", unclean_previous=bool(self.previous))
        self._thread = threading.Thread(target=self._run, name="nova-session", daemon=True)
        self._thread.start()
        atexit.register(self._on_exit)
        self._install_shutdown_handler()

    def _run(self):
        while not self._stop.wait(max(1, SESSION_SNAPSHOT_S)):
            try:
                self.checkpoint()
            except Exception as exc:
                print(f"[session] checkpoint failed: {exc}")

    def checkpoint(self):
        windows = self.snapshot()
        with self._lock:
            if self._stop.is_set():
                return
            self.state.update(windows=windows, updated=time.time())
            atomic_json(self.path, self.state)

    def recovery_offer(self):
        if not self.previous:
            return ""
        apps = self.recovery_apps()
        self.offer_until = time.monotonic() + 60
        names = ", ".join(apps[:6]) or "your previous session"
        return (f"Last time I didn't get a clean exit checkpoint. Want to resume where you left off? "
                f"I saved {names}. Say resume my session, or discard recovery.")

    def recovery_apps(self):
        from nova.skills.apps import app_for_process
        apps = []
        for window in (self.previous or {}).get("windows", []):
            app = app_for_process(window.get("process", ""))
            if app and app not in apps:
                apps.append(app)
        return apps

    def discard_recovery(self):
        with self._lock:
            self.previous = None
            self.state["recovery"] = None
            atomic_json(self.path, self.state)
        self.event("recovery_dismissed")

    def close(self, clean=True, reason="exit"):
        if self._stop.is_set():
            return
        try:
            self.checkpoint()
        except Exception:
            pass
        self._stop.set()
        try:
            self._flush()  # durable memory first; only then mark this session clean
        except Exception as exc:
            clean = False
            print(f"[session] memory checkpoint failed: {exc}")
        with self._lock:
            if not self.state:
                return
            self.state.update(clean_exit=clean, ended=time.time(), end_reason=reason)
            atomic_json(self.path, self.state)
        self.event("closed", clean=clean, reason=reason)
        if self._shutdown_listener:
            self._shutdown_listener.stop()

    def _on_exit(self):
        # main() owns clean exits. An unexpected atexit preserves the dirty marker.
        self.close(clean=False, reason="unexpected process exit")

    def _install_shutdown_handler(self):
        if os.name != "nt":
            return
        handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        @handler_type
        def handler(event):
            if event in (2, 5, 6):  # console close, logoff, Windows shutdown
                self.close(clean=True, reason="Windows session ending")
            return False

        self._handler = handler  # keep the native callback alive
        ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
        from nova.utils.windows_shutdown import ShutdownListener
        self._shutdown_listener = ShutdownListener(lambda: self.close(clean=True, reason="Windows shutdown"))
        self._shutdown_listener.start()


_journal = None


def get_session():
    return _journal


def start_session(flush=None):
    global _journal
    _journal = SessionJournal()
    _journal.start(flush)
    return _journal
