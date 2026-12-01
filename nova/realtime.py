# realtime.py
# Layer 3: the realtime loop that wraps capture -> brain -> speak with optional
# wake word (Nova only engages when called) and barge-in (talk over Nova to stop
# it). Replies stream, so Nova starts talking after the first sentence.
# Controlled by USE_WAKE_WORD / USE_BARGE_IN in config.

from __future__ import annotations

import sounddevice as sd

from nova.utils.cli import (
    print_banner, is_exit_command, is_sleep_command,
    print_you, print_nova, print_status, NovaLine,
)
from nova.brain.gpt_llm import ask_gpt_stream, cancel_reply, get_active_model, warm_up_model
from nova.brain import model_ladder
from nova.representation import build_phase1_processor
from nova.stt.recognizer import listen_and_transcribe
from nova.tts.speaker import speak, speak_stream
from nova.config import (
    SAMPLE_RATE,
    MIC_INDEX,
    USE_WAKE_WORD,
    WAKE_WORD_MODEL,
    WAKE_WORD_THRESHOLD,
    WAKE_DEBUG,
    SLEEP_AFTER_S,
    START_AWAKE,
    USE_PROACTIVE,
    PROACTIVE_ACTIVITY_HOURS,
    PROACTIVE_RAM_ALERT,
)

FRAME = 1280  # 80 ms @ 16 kHz — openWakeWord's expected chunk size


def _wait_for_wake(detector, monitor=None) -> str:
    """Block until the wake phrase is heard, or a proactive nudge is queued.
    Returns 'wake' or 'proactive'."""
    detector.reset()
    with sd.InputStream(
        samplerate=SAMPLE_RATE, device=MIC_INDEX, channels=1,
        dtype="int16", blocksize=FRAME,
    ) as stream:
        while True:
            from nova.ui import state
            if state.stopping():
                return "stop"
            data, _ = stream.read(FRAME)
            if monitor is not None and monitor.has_pending():
                return "proactive"
            if detector.triggered(data[:, 0]):
                return "wake"


def run_realtime() -> None:
    print_banner()
    phase1 = build_phase1_processor()

    detector = None
    if USE_WAKE_WORD:
        from nova.wake.wake_word import WakeWordDetector
        print(f"[wake] loading '{WAKE_WORD_MODEL}'...")
        detector = WakeWordDetector(WAKE_WORD_MODEL, WAKE_WORD_THRESHOLD, WAKE_DEBUG)

    # Proactive monitor: a background thread that queues nudges (reminders,
    # long-activity, resource alerts) for us to speak. It never touches audio.
    monitor = None
    if USE_PROACTIVE:
        from nova.utils.proactive import ProactiveMonitor
        monitor = ProactiveMonitor(
            activity_hours=PROACTIVE_ACTIVITY_HOURS, ram_alert=PROACTIVE_RAM_ALERT
        )
        monitor.start()

    try:
        _conversation(phase1, detector, monitor)
    finally:
        if monitor:
            monitor.stop()


def _conversation(phase1, detector, monitor):
    from nova.ui import state
    from nova.utils import afk
    from nova.utils.session import get_session
    session = get_session()
    offer = session.recovery_offer() if session else ""
    if offer:
        print_nova(offer)
        speak(offer)

    # Once-a-day greeting on the first launch of the day.
    from nova.config import GREET_ON_FIRST_LAUNCH
    if GREET_ON_FIRST_LAUNCH:
        from nova.utils.proactive import first_launch_today, daily_greeting
        if first_launch_today():
            greeting = daily_greeting()
            print_nova(greeting)
            speak(greeting)

    def _say_proactive() -> None:
        """Deliver queued nudges on the voice worker, never the Qt thread."""
        if monitor:
            for msg in monitor.drain():
                print_nova(msg)
                speak(msg)

    def _fit_model(force: bool = False, warm: bool = True) -> None:
        """Run the biggest brain the free VRAM allows (steps down while gaming)."""
        model_ladder.apply(
            force=force, warm=warm,
            on_switch=lambda old, new: print_status(f"brain: {old} -> {new}"),
        )

    _fit_model(force=True)

    # Awake = in an active conversation (listens to every turn, no wake word needed).
    # Asleep = dormant, waiting for the wake word. With no wake word configured she
    # is always awake.
    # A fresh launch should be ready to use.  Wake-word mode takes over after
    # the normal idle timeout instead of making Nova appear to sleep instantly.
    awake = detector is None or START_AWAKE

    while not state.stopping():
        if detector and not awake:
            state.set_phase("sleeping","Say the wake word")
            print_status("asleep — say the wake word to wake me")
            wake_result=_wait_for_wake(detector, monitor)
            if wake_result=="stop":
                return
            if wake_result == "proactive":
                _say_proactive()      # a nudge came due while sleeping — say it, stay asleep
                continue
            awake = True
            # Ollama unloads the model after ~5 idle minutes (about when she dozes
            # off), so start reloading it now, while you're still talking.
            _fit_model(force=True)
            warm_up_model()
            afk.note_voice_activity()
            speak("Yes?")

        _say_proactive()  # deliver any pending nudges before we start listening

        # Awake-with-wake-word: time out after SLEEP_AFTER_S of silence and sleep.
        # No wake word but proactive on: short tick so nudges can still fire.
        # Neither: wait indefinitely.
        if detector:
            timeout = SLEEP_AFTER_S
        elif monitor:
            timeout = 30.0
        else:
            timeout = None
        state.set_phase("listening","I'm listening")
        result = listen_and_transcribe(start_timeout_s=timeout)

        if result is None:  # nothing spoken within the window
            if detector:
                print_status("quiet for a while — dozing off")
                awake = False
                _fit_model(force=True, warm=False)  # give the GPU back
                afk.on_idle()  # mark AFK (skips if you're watching a video)
            # no detector: just loop — _say_proactive() at the top delivers nudges
            continue

        user_input = phase1.process(result).cleaned_text
        if not user_input:
            continue

        afk.note_voice_activity()

        print_you(user_input)

        if is_exit_command(user_input):
            speak("Goodbye!")
            print_status("goodbye")
            model_ladder.unload(get_active_model())
            break

        if is_sleep_command(user_input):
            speak("Going to sleep. Call me when you need me.")
            print_status("going to sleep")
            awake = False
            _fit_model(force=True, warm=False)
            continue

        # Stream the reply: each sentence is spoken (and printed) as soon as the
        # brain finishes it. Talking over her stops the voice and the generation.
        line = NovaLine()
        state.set_phase("thinking",user_input)
        if monitor:
            monitor.busy.set()
        try:
            interrupted = speak_stream(
                ask_gpt_stream(user_input), on_sentence=line, on_interrupt=cancel_reply
            )
        finally:
            if monitor:
                monitor.busy.clear()
        line.end()
        if interrupted:
            print_status("interrupted — go ahead")
        _fit_model()  # between turns: adapt if the GPU got busy (rate-limited)
