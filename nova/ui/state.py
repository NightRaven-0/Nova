"""Small thread-safe presentation state; audio callbacks never wait on UI locks."""
from collections import deque
from dataclasses import dataclass
import threading
import time

_phase = "starting"
_model = ""
_caption = "Waking up"
_error = ""
_lock = threading.Lock()
_levels = deque([(0.0, 0.0)], maxlen=1)
_speech = deque([False], maxlen=1)
_stop = threading.Event()
_power = ("", "", "", 0)


@dataclass(frozen=True)
class AssistantView:
    phase: str
    model: str
    caption: str
    level: float
    error: str = ""
    power_action: str = ""
    power_phase: str = ""
    power_code: str = ""
    power_deadline: float = 0


def set_phase(phase, caption=None):
    global _phase, _caption
    with _lock:
        _phase = phase
        if caption is not None:
            _caption = str(caption)


def set_model(model):
    global _model
    with _lock:
        _model = model


def set_power(action="", phase="", code="", deadline=0):
    global _power
    with _lock:
        _power = (action, phase, code, deadline)


def set_caption(text):
    global _caption
    with _lock:
        _caption = str(text)


def audio_level(level):
    _levels.append((time.monotonic(), min(1.0, max(0.0, float(level)))))
    _speech.append(True)


def speech_finished():
    _speech.append(False)
    _levels.append((time.monotonic(), 0.0))


def snapshot():
    stamp, level = _levels[-1]
    with _lock:
        phase = "speaking" if _speech[-1] else _phase
        return AssistantView(phase, _model, _caption, level if time.monotonic() - stamp < .3 else 0.0, _error, *_power)


def request_stop():
    _stop.set()
    set_phase("stopping", "Finishing up")


def stopping():
    return _stop.is_set()


def reset():
    _stop.clear()
    set_power()
    speech_finished()
    set_phase("starting", "Waking up")
