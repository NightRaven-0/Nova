# utils/audio_utils.py
# RMS calc, silence detection, and energy-VAD utterance recording.

from __future__ import annotations

import numpy as np
import sounddevice as sd
from collections import deque
from nova.config import UTTERANCE_SILENCE_MS, MIC_SPEECH_THRESHOLD, MIC_PREROLL_MS

_interrupted_audio = None


def keep_interruption(audio):
    global _interrupted_audio
    _interrupted_audio = audio


def take_interruption():
    global _interrupted_audio
    audio, _interrupted_audio = _interrupted_audio, None
    return audio


def rms(frame: np.ndarray) -> float:
    """Root-mean-square energy of a float32 audio frame in [-1, 1]."""
    if frame.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))


def record_utterance(
    samplerate: int = 16000,
    mic_index=None,
    frame_ms: int = 30,
    silence_threshold: float = MIC_SPEECH_THRESHOLD,
    silence_ms: int = UTTERANCE_SILENCE_MS,
    max_seconds: float = 15.0,
    start_timeout_s: float | None = None,
    initial_audio: np.ndarray | None = None,
    preroll_ms: int = MIC_PREROLL_MS,
) -> np.ndarray | None:
    """Record a single spoken utterance using a simple energy VAD.

    Waits for speech to start, captures until `silence_ms` of quiet (or
    `max_seconds`), and returns a mono float32 numpy array at `samplerate`.
    Returns None if nothing was spoken before `start_timeout_s`.
    """
    frame_len = max(1, int(samplerate * frame_ms / 1000))
    silence_frames = max(1, int(silence_ms / frame_ms))
    max_frames = max(1, int(max_seconds * 1000 / frame_ms))
    start_timeout_frames = (
        None if start_timeout_s is None else int(start_timeout_s * 1000 / frame_ms)
    )

    captured: list[np.ndarray] = [initial_audio] if initial_audio is not None and initial_audio.size else []
    started = bool(captured)
    silent_run = 0
    waited = 0
    recent = deque(maxlen=max(1, int(preroll_ms / frame_ms)))
    captured_samples = sum(part.size for part in captured)

    with sd.InputStream(
        samplerate=samplerate,
        device=mic_index,
        channels=1,
        dtype="float32",
        blocksize=frame_len,
    ) as stream:
        while True:
            from nova.ui import state
            if state.stopping():
                return None
            data, _ = stream.read(frame_len)
            frame = data[:, 0].copy()
            level = rms(frame)

            if not started:
                recent.append(frame)
                if level >= silence_threshold:
                    from nova.utils.afk import note_voice_activity
                    note_voice_activity()
                    state.set_phase("recording")
                    started = True
                    captured.extend(recent)
                    captured_samples += sum(part.size for part in recent)
                    recent.clear()
                else:
                    waited += 1
                    if start_timeout_frames is not None and waited >= start_timeout_frames:
                        return None
                continue

            captured.append(frame)
            captured_samples += frame.size
            if level < silence_threshold:
                silent_run += 1
                if silent_run >= silence_frames:
                    break
            else:
                silent_run = 0

            if captured_samples >= max_frames * frame_len:
                break

    if not captured:
        return None
    return np.concatenate(captured).astype(np.float32)
