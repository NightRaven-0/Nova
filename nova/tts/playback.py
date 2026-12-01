"""Owned, abortable audio playback. Cancellation discards every queued sample."""
from __future__ import annotations

import math
import os
import queue
import threading
import time
from collections import deque

import numpy as np
from nova.config import (SAMPLE_RATE, MIC_INDEX, BARGE_RMS_THRESHOLD, BARGE_MIN_MS, BARGE_USE_VAD)


class SpeechGate:
    """Sustained speech detector; Silero rejects clicks/keyboard noise when available."""
    def __init__(self, threshold=BARGE_RMS_THRESHOLD, duration_ms=BARGE_MIN_MS):
        self.threshold = threshold
        self.required = max(1, math.ceil(duration_ms / 32))
        self.count = 0
        self.peak = 0.0
        self.session = None
        if BARGE_USE_VAD:
            try:
                from faster_whisper.vad import get_vad_model
                self.session = get_vad_model().session
                self.names = {item.name for item in self.session.get_inputs()}
                self.context = np.zeros((1, 64), np.float32)
                self.h = np.zeros((1, 1, 128), np.float32)
                self.c = np.zeros((1, 1, 128), np.float32)
                self.state = np.zeros((2, 1, 128), np.float32)
            except Exception as exc:
                print(f"[barge-in] speech VAD unavailable; using microphone energy: {exc}")

    def feed(self, samples):
        samples = samples.astype(np.float32).reshape(-1)
        if samples.size != 512:
            return False
        level = float(np.sqrt(np.mean(samples * samples)))
        self.peak = max(level, self.peak)
        speech = level >= self.threshold
        if self.session is not None:
            audio = np.concatenate((self.context, samples.reshape(1, -1)), axis=1)
            if "h" in self.names:
                probability, self.h, self.c = self.session.run(None, {"input": audio, "h": self.h, "c": self.c})
            else:
                probability, self.state = self.session.run(None, {
                    "input": audio, "state": self.state, "sr": np.array(16000, dtype=np.int64)})
            self.context = samples[-64:].reshape(1, -1)
            speech = speech and float(np.asarray(probability).max()) >= 0.5
        self.count = self.count + 1 if speech else 0
        return self.count >= self.required


class AudioQueue:
    def __init__(self):
        self.items = queue.Queue(maxsize=8)
        self.events = queue.SimpleQueue()
        self.stop = threading.Event()
        self.finished = threading.Event()
        self.current = np.zeros(0, dtype=np.int16)
        self.offset = 0
        self.started = False

    def put(self, item):
        while not self.stop.is_set():
            try:
                self.items.put(item, timeout=0.05)
                return True
            except queue.Full:
                pass
        return False

    def abort(self):
        self.stop.set()
        self.current = np.zeros(0, dtype=np.int16)
        while True:
            try:
                self.items.get_nowait()
            except queue.Empty:
                break

    def fill(self, output):
        output.fill(0)
        if self.stop.is_set():
            return False
        position = 0
        while position < len(output):
            if self.offset >= len(self.current):
                try:
                    kind, value = self.items.get_nowait()
                except queue.Empty:
                    return True
                if kind == "done":
                    self.finished.set()
                    return False
                if kind != "audio":
                    self.events.put((kind, value))
                    continue
                self.current, self.offset = value, 0
            count = min(len(output) - position, len(self.current) - self.offset)
            output[position:position + count, 0] = self.current[self.offset:self.offset + count]
            self.started = True
            self.offset += count
            position += count
        return True


def run(sentences, on_sentence=None, on_interrupt=None, barge_in=True):
    import sounddevice as sd
    from nova.tts.piper_tts import _get_voice
    from nova.utils.audio_utils import keep_interruption

    audio = AudioQueue()
    voice = _get_voice()
    rate = voice.config.sample_rate
    interrupted = False
    producer_done = threading.Event()

    def produce():
        iterator = iter(sentences)
        try:
            for text in iterator:
                if audio.stop.is_set():
                    break
                # Mark a sentence only when its first audio is ready to play.
                first = True
                for chunk in voice.synthesize(text):
                    if audio.stop.is_set():
                        break
                    if chunk.sample_rate != rate:
                        raise RuntimeError("Piper changed sample rate during playback")
                    if first:
                        if not audio.put(("start", text)):
                            break
                        first = False
                    samples = chunk.audio_int16_array
                    # Bound look-ahead by AUDIO duration, not number of whole sentences.
                    for offset in range(0, samples.size, max(1, rate // 10)):
                        if not audio.put(("audio", samples[offset:offset + rate // 10])):
                            break
                if not first and not audio.stop.is_set():
                    audio.put(("end", text))
        except Exception as exc:
            if not audio.stop.is_set():
                print(f"[speaker] reply failed: {exc}")
        finally:
            close = getattr(iterator, "close", None)
            try:
                if close:
                    close()
            finally:
                producer_done.set()
                audio.put(("done", None))

    def callback(output, frames, timing, status):
        from nova.ui import state
        if audio.stop.is_set() or state.stopping():
            audio.stop.set()
            output.fill(0)
            state.speech_finished()
            raise sd.CallbackAbort
        ongoing=audio.fill(output)
        if audio.started:
            level=float(np.sqrt(np.mean(output.astype(np.float32)**2)))/32768
            state.audio_level(level)
        if not ongoing:
            raise sd.CallbackStop

    gate = SpeechGate() if barge_in else None
    mic = output = None
    recent = deque(maxlen=16)  # half a second of pre-roll preserves the interrupting words
    try:
        output = sd.OutputStream(samplerate=rate, channels=1, dtype="int16",
                                 blocksize=max(1, rate // 50), latency="low", callback=callback)
        output.start()
        if barge_in:
            try:
                mic = sd.InputStream(samplerate=SAMPLE_RATE, device=MIC_INDEX,
                                     channels=1, dtype="float32", blocksize=512)
                mic.start()
            except Exception as exc:
                print(f"[barge-in] microphone unavailable: {exc}")
                mic = None
        threading.Thread(target=produce, name="nova-speech", daemon=True).start()
        started_at = None
        while output.active:
            while not audio.events.empty():
                kind, text = audio.events.get()
                if kind == "start":
                    started_at = started_at or time.monotonic()
                    if on_sentence:
                        on_sentence(text)
                    getattr(sentences, "sentence_started", lambda _: None)(text)
                elif kind == "end":
                    getattr(sentences, "sentence_finished", lambda _: None)(text)
            if mic is None:
                time.sleep(0.01)
                continue
            data, _ = mic.read(512)
            frame = data[:, 0].copy()
            recent.append(frame)
            if started_at and time.monotonic() - started_at >= 0.15 and gate.feed(frame):
                from nova.utils.afk import note_voice_activity
                note_voice_activity()
                interrupted = True
                # Abort the actual stream FIRST. No stream.stop() buffer drain.
                audio.abort()
                output.abort()
                keep_interruption(np.concatenate(list(recent)))
                if on_interrupt:
                    on_interrupt()
                break
        # Drain sentence acknowledgements from the final callback.
        while not audio.events.empty():
            kind, text = audio.events.get()
            if kind == "end":
                getattr(sentences, "sentence_finished", lambda _: None)(text)
    finally:
        from nova.ui import state
        state.speech_finished()
        if output is not None:
            if not audio.finished.is_set():
                audio.abort()
                output.abort()
                if not interrupted and on_interrupt:
                    on_interrupt()
            output.close()
        if mic is not None:
            mic.abort()
            mic.close()
        getattr(sentences, "finish_playback", lambda **_: None)(interrupted=interrupted or not audio.finished.is_set())
    if gate and os.getenv("BARGE_DEBUG") == "1":
        print(f"[barge-in] peak={gate.peak:.3f}, threshold={gate.threshold:.3f}, interrupted={interrupted}")
    return interrupted
