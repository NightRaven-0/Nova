# tts/voice.py
# Picks the TTS backend at call time (lazy import).

from nova.config import TTS_BACKEND


def speak(text: str) -> None:
    if TTS_BACKEND == "none":
        print(f"Nova: {text}")
        return
    if TTS_BACKEND == "elevenlabs":
        from nova.tts.elevenlabs_tts import speak as _impl
    else:  # default: piper
        from nova.tts.piper_tts import speak as _impl
    _impl(text)
