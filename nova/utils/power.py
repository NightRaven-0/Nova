"""One-time voice confirmation, a cancellable countdown, and checked execution."""
from collections import deque
import math
import re
import secrets
import threading
import time


def normalize_code(value):
    words = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "too": "2", "to": "2",
             "three": "3", "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
    parts = re.findall(r"[a-z]+|\d+", str(value or "").lower())
    if any(part not in words and not part.isdecimal() for part in parts):
        return ""
    code = "".join(words.get(part, part) for part in parts)
    return code if re.fullmatch(r"[0-9]{4}", code) else ""


def _checkpoint():
    from nova.brain.gpt_llm import flush_memory
    from nova.utils.session import get_session
    flush_memory()
    session = get_session()
    if session:
        session.checkpoint()


def _publish(status):
    from nova.ui import state
    state.set_power(status.get("action", ""), status.get("phase", ""), status.get("code", ""), status.get("deadline", 0))
    from nova.config import PROJECT_ROOT
    from nova.utils.state import atomic_json
    # The spoken code is ephemeral; keep it out of the durable diagnostic file.
    try:
        atomic_json(PROJECT_ROOT / "data/power-action.json", {key: value for key, value in status.items() if key != "code"})
    except OSError as exc:
        print(f"[power] couldn't save status: {exc}")


class PowerController:
    def __init__(self, executor=None, checkpoint=None, publish=None, timer_factory=None, clock=None, code_factory=None,
                 countdown_s=60, confirmation_s=45):
        from nova.utils.windows_power import execute
        self.executor = executor or execute
        self.checkpoint = checkpoint or _checkpoint
        self.publish = publish or _publish
        self.timer_factory = timer_factory or threading.Timer
        self.clock = clock or time.monotonic
        self.code_factory = code_factory or (lambda: str(1000 + secrets.randbelow(9000)))
        self.countdown_s = countdown_s
        self.confirmation_s = confirmation_s
        self.lock = threading.RLock()
        self.pending = None
        self.timer = None
        self.notices = deque()
        self.last = "No pending power action."

    def _update(self):
        self.publish(dict(self.pending) if self.pending else {"phase": "idle", "message": self.last})

    def _timer(self, seconds, callback):
        timer = self.timer_factory(seconds, callback)
        timer.daemon = True
        self.timer = timer
        timer.start()

    def request(self, action, immediate=False, delay_s=None):
        if action not in {"sleep", "shutdown", "restart"}:
            return "That power action is not available."
        with self.lock:
            if self.pending and self.pending["phase"] == "executing":
                return "Windows is already processing the confirmed power action."
            if self.timer:
                self.timer.cancel()
            job = {"action": action, "phase": "confirmation", "code": self.code_factory(), "attempts": 0,
                   "deadline": self.clock() + self.confirmation_s,
                   "delay": 0 if immediate or action == "sleep" else (self.countdown_s if delay_s is None else delay_s)}
            self.pending = job
            self._update()
            self._timer(self.confirmation_s, lambda: self._expire(job))
            code = " ".join(job["code"])
            timing = "then immediately" if job["delay"] == 0 else f"then in {job['delay']:g} seconds"
            return f"To {action}, say confirm {action} {code} within {self.confirmation_s:g} seconds; {timing}. Say cancel to stop."

    def _expire(self, job):
        with self.lock:
            if self.pending is job and job["phase"] == "confirmation":
                self.pending = None
                self.last = "The power confirmation expired."
                self._update()

    def confirm(self, action, code):
        with self.lock:
            job = self.pending
            if not job or job["phase"] != "confirmation":
                return "There is no active power request to confirm."
            if self.clock() >= job["deadline"]:
                self._expire(job)
                return "That confirmation expired. Request the power action again."
            if action and action != job["action"]:
                return f"The pending request is {job['action']}; say its confirmation code or cancel."
            if not normalize_code(code):
                return f"Say confirm {job['action']} followed by the four digits I gave you."
            if not secrets.compare_digest(normalize_code(code), job["code"]):
                job["attempts"] += 1
                if job["attempts"] >= 3:
                    self.cancel()
                    return "Too many incorrect codes. The power request was cancelled."
                return "That code doesn't match. Try again or say cancel."
            self.timer.cancel()
            job["phase"] = "countdown"
            job["code"] = ""
            job["deadline"] = self.clock() + job["delay"]
            self._update()
            # A short grace lets the acknowledgement start speaking for 'now'
            # and sleep. It is not the normal one-minute countdown.
            self._timer(job["delay"] or 2, lambda: self._execute(job))
            if job["delay"]:
                return f"{job['action'].capitalize()} confirmed. In {job['delay']:g} seconds. Say cancel {job['action']} to stop."
            return f"{job['action'].capitalize()} confirmed. Executing now."

    def _execute(self, job):
        with self.lock:
            if self.pending is not job or job["phase"] != "countdown":
                return
            job["phase"] = "executing"
            self._update()
        try:
            self.checkpoint()
            self.executor(job["action"])
            message = f"Windows accepted the {job['action']} request."
        except Exception as exc:
            message = f"Windows couldn't {job['action']}: {exc}"
            with self.lock:
                self.notices.append(message)
            print(f"[power] {message}")
        with self.lock:
            if self.pending is job:
                self.pending = None
                self.last = message
                self._update()

    def cancel(self):
        with self.lock:
            if not self.pending:
                return "There is no pending power action."
            if self.pending["phase"] == "executing":
                return "Windows is already processing the power action; the countdown has ended."
            action = self.pending["action"]
            if self.timer:
                self.timer.cancel()
            self.pending = None
            self.last = f"Cancelled the pending {action}."
            self._update()
            return self.last

    def status(self):
        with self.lock:
            job = self.pending
            if not job:
                return self.last
            if job["phase"] == "confirmation":
                if self.clock() >= job["deadline"]:
                    self._expire(job)
                    return self.last
                return f"Waiting for confirm {job['action']} {' '.join(job['code'])}, or say cancel."
            if job["phase"] == "executing":
                return f"Windows is processing {job['action']}."
            remaining = max(0, math.ceil(job["deadline"] - self.clock()))
            return f"{job['action'].capitalize()} in {remaining} seconds. Say cancel {job['action']} to stop."

    def needs_polling(self):
        with self.lock:
            return bool(self.pending or self.notices)

    def drain_notices(self):
        with self.lock:
            items = list(self.notices)
            self.notices.clear()
            return items


controller = PowerController()
