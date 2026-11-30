"""Reviewed replies to the CURRENT Discord conversation; no account tokens."""
import threading
import time
from nova.skills.registry import skill
from nova.utils.desktop import window_info, focused_editor

_pending = None
_lock = threading.Lock()


@skill(name="draft_message", description="Prepare a reply for the currently open Discord conversation. First inspect messages with observe_screen if needed. Reads the draft back and waits for a separate user 'send it' command. Does not send or type.",
       parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
       examples=["reply that I'll be there in ten minutes", "draft a reply to this message"])
def draft_message(args):
    global _pending
    window = window_info()
    if window.get("process", "").lower() not in {"discord.exe", "discordcanary.exe", "discordptb.exe"}:
        return "Open the intended Discord conversation first, then ask me to draft the reply."
    text = (args.get("text") or "").strip()
    if not text or len(text) > 1900:
        return "Please give me a reply between 1 and 1900 characters."
    # A single Enter sends in Discord: multiline text must never inject Enter presses.
    text = " ".join(text.splitlines())
    with _lock:
        _pending = {"text": text, "window": window, "expires": time.monotonic() + 120}
    return f"Draft for {window['title']}: {text} Say send it to send, or discard the reply. Keep this conversation open and click its empty message box."


def discard_pending():
    global _pending
    with _lock:
        _pending = None
    return "Discarded the message draft."


def _same_window(first, second):
    return all(first.get(key) == second.get(key) for key in ("hwnd", "pid", "process", "title"))


def send_pending():
    """Only the deterministic utterance router calls this, never an LLM tool."""
    global _pending
    with _lock:
        pending, _pending = _pending, None
    if not pending or time.monotonic() > pending["expires"]:
        return "There's no current message draft to send."
    if not _same_window(pending["window"], window_info()):
        return "The Discord conversation changed. Please ask me to draft the reply again."
    editor = focused_editor()
    if not editor or editor.get("value", "").strip():
        with _lock:
            _pending = pending
        return "Click the empty Discord message box, then say send it again."
    if not _same_window(pending["window"], window_info()):
        return "The focused conversation changed, so I didn't type or send anything."
    from nova.skills.typing import _send_text_windows, _press_enter_windows
    sent = _send_text_windows(pending["text"])
    if sent != len(pending["text"].encode("utf-16-le")) // 2:
        return "Windows didn't accept the complete draft. I left it unsent; please review the message box."
    after = focused_editor()
    if (not _same_window(pending["window"], window_info()) or not after
            or after["id"] != editor["id"] or after["value"].strip() != pending["text"]):
        return "I couldn't verify the draft in the same message box. I left it unsent for you to review."
    _press_enter_windows()
    return "Pressed Send in Discord."


def send_afk_reply(text, window, message_id, read_message):
    """Unattended delivery is available ONLY while truly AFK; no LLM may call it."""
    from nova.utils import afk
    if not afk.is_afk() or not _same_window(window, window_info()):
        return "User returned or conversation changed; AFK reply cancelled."
    latest = read_message(window)
    if not latest or latest["id"] != message_id:
        return "The incoming message changed; AFK reply cancelled."
    editor = focused_editor()
    if not editor or editor.get("value", "").strip():
        return "No verified empty Discord message box; AFK reply not typed."
    if not afk.is_afk() or not _same_window(window, window_info()):
        return "User returned; AFK reply cancelled."
    from nova.skills.typing import _send_text_windows, _press_enter_windows
    text = " ".join(text.splitlines())[:1900]
    count = _send_text_windows(text)
    afk.note_synthetic_input()
    after = focused_editor()
    if (count != len(text.encode("utf-16-le")) // 2 or not afk.is_afk()
            or not _same_window(window, window_info()) or not after
            or after["id"] != editor["id"] or after["value"].strip() != text):
        return "AFK draft left unsent because activity or message-box verification changed."
    _press_enter_windows()
    afk.note_synthetic_input()
    return "AFK reply sent."
