"""Speech output with immediate playback abortion and sentence delivery receipts."""
from nova.config import TTS_BACKEND, USE_BARGE_IN


def speak(text, barge_in=None):
    return speak_stream([text], barge_in=barge_in)


def speak_stream(sentences, on_sentence=None, on_interrupt=None, barge_in=None):
    if TTS_BACKEND == "piper":
        from nova.tts.playback import run
        return run(sentences, on_sentence, on_interrupt,
                   USE_BARGE_IN if barge_in is None else barge_in)
    from nova.tts.voice import speak as say
    try:
        for text in sentences:
            if on_sentence:
                on_sentence(text)
            getattr(sentences, "sentence_started", lambda _: None)(text)
            if TTS_BACKEND != "none":
                say(text)
            getattr(sentences, "sentence_finished", lambda _: None)(text)
    finally:
        getattr(sentences, "finish_playback", lambda **_: None)(interrupted=False)
    return False
