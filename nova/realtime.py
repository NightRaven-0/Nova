# realtime.py
# Layer 3: the realtime loop that wraps capture -> brain -> speak with optional
# wake word (Nova only engages when called) and barge-in (talk over Nova to stop
# it). Replies stream, so Nova starts talking after the first sentence.
# Controlled by USE_WAKE_WORD / USE_BARGE_IN in config.

from __future__ import annotations

import sounddevice as sd

from nova.utils.cli import (
    print_banner, is_exit_command, is_sleep_command, is_wake_command,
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


def _wait_for_wake(detector) -> str:
    """Sleep until the wake phrase or shutdown; queued nudges cannot wake Nova."""
    from nova.ui import state
    if detector is None:
        # No wake model configured: inspect only explicit wake phrases through STT.
        # No utterance here reaches the LLM, tools, or an active conversation.
        while not state.stopping():
            result = listen_and_transcribe(start_timeout_s=1)
            state.set_phase("sleeping","Say 'wake up Nova'")
            if is_wake_command(result):
                return "wake"
        return "stop"
    detector.reset()
    with sd.InputStream(
        samplerate=SAMPLE_RATE, device=MIC_INDEX, channels=1,
        dtype="int16", blocksize=FRAME,
    ) as stream:
        while True:
            if state.stopping():
                return "stop"
            data, _ = stream.read(FRAME)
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
        monitor.set_awake(detector is None or START_AWAKE)
        monitor.start()

    try:
        _conversation(phase1, detector, monitor)
    finally:
        if monitor:
            monitor.stop()


def _conversation(phase1, detector, monitor):
    from nova.ui import state
    from nova.utils import afk
    awake = detector is None or START_AWAKE
    if monitor:
        monitor.set_awake(awake)
    startup_messages = []
    from nova.utils.session import get_session
    session = get_session()
    offer = session.recovery_offer() if session else ""
    if offer:
        startup_messages.append(offer)

    # Once-a-day greeting on the first launch of the day.
    from nova.config import GREET_ON_FIRST_LAUNCH
    if GREET_ON_FIRST_LAUNCH:
        from nova.utils.proactive import first_launch_today, daily_greeting
        if first_launch_today():
            greeting = daily_greeting()
            startup_messages.append(greeting)

    def _say_proactive() -> None:
        """Deliver queued nudges on the voice worker, never the Qt thread."""
        if awake and monitor:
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
    # Asleep = dormant, waiting for the wake word. Without a configured wake model,
    # an explicit sleep command uses the wake-only STT fallback.
    # A fresh launch should be ready to use.  Wake-word mode takes over after
    # the normal idle timeout instead of making Nova appear to sleep instantly.
    while not state.stopping():
        from nova.utils.power import controller as power
        for notice in power.drain_notices():
            print_nova(notice)
            speak(notice)
        if not awake:
            state.set_phase("sleeping","Say the wake word")
            print_status("asleep — say the wake word to wake me")
            wake_result=_wait_for_wake(detector)
            if wake_result=="stop":
                return
            awake = True
            if monitor:
                monitor.set_awake(True)
            # Ollama unloads the model after ~5 idle minutes (about when she dozes
            # off), so start reloading it now, while you're still talking.
            _fit_model(force=True)
            warm_up_model()
            afk.note_voice_activity()
            speak("Yes?")

        for message in startup_messages:
            print_nova(message)
            speak(message)
        startup_messages.clear()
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
        power_poll = power.needs_polling()
        if power_poll:
            timeout = 1.0
        state.set_phase("listening","I'm listening")
        result = listen_and_transcribe(start_timeout_s=timeout)

        if result is None:  # nothing spoken within the window
            if power_poll:
                continue
            if detector:
                print_status("quiet for a while — dozing off")
                awake = False
                if monitor:
                    monitor.set_awake(False)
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
            power.cancel()
            speak("Goodbye!")
            print_status("goodbye")
            model_ladder.unload(get_active_model())
            break

        if is_sleep_command(user_input):
            awake = False
            if monitor:
                monitor.set_awake(False)
            speak("Going to sleep. Call me when you need me.")
            print_status("going to sleep")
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
