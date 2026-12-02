from nova.utils.cli import print_banner, is_exit_command, is_sleep_command, print_you, print_status, NovaLine
from nova.stt.recognizer import listen_and_transcribe
from nova.brain.gpt_llm import ask_gpt_stream, get_active_model
from nova.tts.speaker import speak, speak_stream
from nova.representation import build_phase1_processor
from nova.config import USE_WAKE_WORD, USE_BARGE_IN


def _simple_loop():
    """Plain listen -> reply -> speak loop (no wake word, no barge-in)."""
    print_banner()
    phase1_processor = build_phase1_processor()
    from nova.utils.session import get_session
    offer = get_session().recovery_offer() if get_session() else ""
    if offer:
        speak(offer)

    from nova.ui import state
    while not state.stopping():
        from nova.utils.power import controller as power
        for notice in power.drain_notices():
            print_status(notice)
            speak(notice)
        state.set_phase("listening", "I'm listening")
        raw_text = listen_and_transcribe(start_timeout_s=1) if power.needs_polling() else listen_and_transcribe()
        if not raw_text:
            continue

        user_input = phase1_processor.process(raw_text).cleaned_text
        if not user_input:
            continue

        from nova.utils.afk import note_voice_activity
        note_voice_activity()

        print_you(user_input)

        if is_exit_command(user_input):
            power.cancel()
            speak("Goodbye!")
            print_status("goodbye")
            from nova.brain import model_ladder
            model_ladder.unload(get_active_model())
            break

        if is_sleep_command(user_input):
            from nova.realtime import _wait_for_wake
            speak("Going to sleep. Call me when you need me.")
            state.set_phase("sleeping","Say 'wake up Nova'")
            if _wait_for_wake(None) == "stop":
                break
            speak("Yes?")
            continue

        line = NovaLine()
        state.set_phase("thinking",user_input)
        speak_stream(ask_gpt_stream(user_input), on_sentence=line)
        line.end()


def _run():
    from nova.ui import state
    from nova.config import LOCAL_LLM_MODEL
    state.set_model(LOCAL_LLM_MODEL)
    state.set_phase("starting","Waking up")
    if state.stopping():
        return
    # Tidy up Nova's own old logs (>7 days) so activity logs never pile up.
    from nova.utils.logs import purge_old_logs
    deleted, freed = purge_old_logs(retention_days=7)
    if deleted:
        print(f"[logs] removed {deleted} old log file(s), freed {freed/1e6:.1f} MB")

    # Make sure the local brain is reachable before we start (starts Ollama if
    # it isn't running — common after a reboot/power cut).
    from nova.config import LLM_BACKEND, TTS_BACKEND
    if LLM_BACKEND == "ollama":
        from nova.brain.gpt_llm import ensure_ollama, warm_up_model
        ensure_ollama()
        if state.stopping():
            return
        warm_up_model()  # load the model into VRAM now, not on the first question

    if TTS_BACKEND == "piper":
        from nova.tts.piper_tts import warm_up
        warm_up()

    # The realtime loop adds wake word and/or barge-in; fall back to the simple
    # loop only when both are disabled.
    if USE_WAKE_WORD or USE_BARGE_IN:
        from nova.realtime import run_realtime
        run_realtime()
    else:
        _simple_loop()


def main(overlay=True):
    import signal
    from nova.brain.gpt_llm import flush_memory, cancel_reply
    from nova.utils.session import start_session
    session = start_session(flush_memory)
    clean = False
    reason = "unexpected error"

    def terminate(_signal, _frame):
        session.close(clean=True, reason="termination signal")
        raise SystemExit(0)

    old_term = signal.signal(signal.SIGTERM, terminate)
    try:
        from nova.ui import state
        state.reset()
        from nova.config import ISLAND_ENABLED
        if overlay and ISLAND_ENABLED:
            try:
                from nova.ui.app import run_with_overlay
            except ImportError:
                print("[island] Qt isn't installed; using the console. Install requirements.txt to enable the island.")
                _run()
            else:
                run_with_overlay(_run)
        else:
            _run()
        clean, reason = True, "normal exit"
    except KeyboardInterrupt:
        clean, reason = True, "keyboard interrupt"
    finally:
        from nova.utils.power import controller as power
        power.cancel()
        cancel_reply()
        session.close(clean=clean, reason=reason)
        signal.signal(signal.SIGTERM, old_term)


if __name__ == "__main__":
    main()
