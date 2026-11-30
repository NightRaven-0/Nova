"""Explicit model tiers and temporary gaming mode with automatic restoration."""
import threading
import time
from nova.config import EVERYDAY_MODEL, GAMING_MODEL, GAME_PROCESS_NAMES

_lock = threading.RLock()
_previous = None
_generation = 0


def gaming_active():
    with _lock:
        return _previous is not None


def game_running():
    import psutil
    if GAME_PROCESS_NAMES:
        for process in psutil.process_iter(["name"]):
            if (process.info["name"] or "").lower() in GAME_PROCESS_NAMES:
                return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return bool(winreg.QueryValueEx(key, "RunningAppID")[0])
    except (ImportError, OSError):
        return False


def switch(tag, preserve_gaming=False):
    global _previous, _generation
    from nova.brain import model_ladder
    from nova.brain.gpt_llm import get_active_model, set_active_model, warm_up_model
    installed = model_ladder.installed_tags(refresh=True)
    if installed is None:
        return "I can't reach Ollama, so I kept the current model."
    if tag not in installed:
        return f"{tag} isn't installed, so I kept the current model."
    with _lock:
        old = get_active_model()
        if not preserve_gaming:
            _previous = None
            _generation += 1
        set_active_model(tag)
        model_ladder.note_manual_switch(tag)
        if old != tag:
            model_ladder.unload(old)
        warm_up_model()
    from nova.utils.session import get_session
    journal = get_session()
    if journal:
        journal.event("model_changed", old=old, model=tag)
    return f"I'm using {tag}."


def enter_gaming():
    global _previous, _generation
    from nova.brain.gpt_llm import get_active_model
    with _lock:
        if _previous is not None:
            return f"Gaming mode is already on; I'll return to {_previous} when you're done."
        previous = get_active_model()
        reply = switch(GAMING_MODEL, preserve_gaming=True)
        if get_active_model() != GAMING_MODEL:
            return reply
        _previous = previous
        _generation += 1
        generation = _generation
        threading.Thread(target=_watch_game, args=(generation,), name="nova-gaming", daemon=True).start()
        return f"Gaming mode on with {GAMING_MODEL}. I'll return to {previous} after the game closes, or say done gaming."


def leave_gaming():
    with _lock:
        target = _previous
        if target is None:
            return "Gaming mode isn't active."
        # Preserve the return target if Ollama is temporarily unreachable.
        reply = switch(target, preserve_gaming=True)
        from nova.brain.gpt_llm import get_active_model
        if get_active_model() == target:
            _clear_gaming()
        return "Gaming mode off. " + reply


def _clear_gaming():
    global _previous, _generation
    _previous = None
    _generation += 1


def _watch_game(generation):
    seen, absent = False, 0
    while True:
        time.sleep(5)
        with _lock:
            if generation != _generation or _previous is None:
                return
        active = game_running()
        seen = seen or active
        absent = 0 if active else absent + 1
        if seen and absent >= 3:
            from nova.brain.gpt_llm import _brain
            if _brain is not None and _brain._lock.locked():
                continue  # don't unload a model in the middle of its reply
            with _lock:
                if generation != _generation:
                    return
                reply = leave_gaming()
            print(f"\n[brain] {reply}")
            return
