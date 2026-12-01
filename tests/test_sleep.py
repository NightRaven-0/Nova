"""Sleep is quiet: no ambient screen reads, queued chatter, or nudge wake-ups."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from nova.ui import state
from nova.utils.proactive import ProactiveMonitor


class SleepMonitorTests(unittest.TestCase):
    def test_sleep_prevents_screen_and_activity_inspection(self):
        monitor=ProactiveMonitor()
        with patch("nova.utils.desktop.window_info") as window, \
                patch("nova.skills.screen.observe_screen") as observe, \
                patch("nova.utils.proactive._active_window_title") as title:
            monitor._check_companion()
            monitor._check_activity()
        window.assert_not_called();observe.assert_not_called();title.assert_not_called()

    def test_sleep_discards_chatter_and_defers_reminders_until_wake(self):
        monitor=ProactiveMonitor();monitor.set_awake(True)
        monitor._emit("stale screen observation")
        with patch("nova.utils.proactive._pop_due",return_value=[{"text":"stretch"}]):
            monitor._check_reminders()
        monitor.set_awake(False)
        monitor._emit("late chatter")
        self.assertEqual(monitor.drain(),[])
        monitor.set_awake(True)
        self.assertEqual(monitor.drain(),["Reminder: stretch."])

    def test_inflight_observation_is_discarded_after_sleep_even_if_woken_again(self):
        for wake_again in (False,True):
            with self.subTest(wake_again=wake_again):
                monitor=ProactiveMonitor();monitor.set_awake(True)
                monitor._companion_title="Editor"
                monitor._companion_changed=monitor._companion_last=0
                def observe(args,*,should_continue):
                    self.assertTrue(should_continue())
                    monitor.set_awake(False)
                    if wake_again: monitor.set_awake(True)
                    self.assertFalse(should_continue())
                    return json.dumps({"visual_description":"Stale screen contents"})
                with patch("nova.utils.desktop.window_info",return_value={"title":"Editor"}), \
                        patch("nova.brain.model_policy.gaming_active",return_value=False), \
                        patch("nova.utils.afk.is_afk",return_value=False), \
                        patch("nova.skills.screen.companion_enabled",return_value=True), \
                        patch("nova.skills.screen.observe_screen",side_effect=observe) as capture:
                    monitor._check_companion()
                capture.assert_called_once()
                self.assertFalse(monitor.has_pending())

    def test_cancelled_observation_does_not_read_the_foreground_window(self):
        from nova.skills.screen import observe_screen
        with patch("nova.skills.screen.window_info") as window:
            result=json.loads(observe_screen({},should_continue=lambda:False))
        self.assertTrue(result["cancelled"])
        window.assert_not_called()

    def test_sleep_during_window_lookup_prevents_accessibility_and_vision(self):
        from nova.skills.screen import observe_screen
        allowed=iter((True,False))
        with patch("nova.skills.screen.window_info",return_value={"hwnd":123,"title":"Editor"}), \
                patch("nova.skills.screen.accessibility_text") as read, \
                patch("nova.skills.screen._vision") as vision:
            observe_screen({},should_continue=lambda:next(allowed))
        read.assert_not_called();vision.assert_not_called()


class SleepLoopTests(unittest.TestCase):
    def setUp(self):
        state.reset()

    def tearDown(self):
        state.reset()

    def test_start_asleep_waits_for_wake_without_speaking_or_transcribing(self):
        from nova.realtime import _conversation
        session=Mock();session.recovery_offer.return_value="Resume your previous session?"
        monitor=ProactiveMonitor()
        with patch("nova.realtime.START_AWAKE",False), patch("nova.config.GREET_ON_FIRST_LAUNCH",False), \
                patch("nova.utils.session.get_session",return_value=session), \
                patch("nova.realtime._wait_for_wake",return_value="stop") as wait, \
                patch("nova.realtime.model_ladder.apply"), patch("nova.realtime.print_status"), \
                patch("nova.realtime.speak") as speak, patch("nova.realtime.listen_and_transcribe") as listen:
            _conversation(Mock(),Mock(),monitor)
        wait.assert_called_once();speak.assert_not_called();listen.assert_not_called()
        self.assertEqual(state.snapshot().phase,"sleeping")

    def test_manual_sleep_and_idle_sleep_suspend_the_monitor(self):
        from nova.realtime import _conversation
        for result in ("sleep",None):
            with self.subTest(result=result):
                state.reset();monitor=ProactiveMonitor()
                phase1=Mock();phase1.process.return_value=SimpleNamespace(cleaned_text="sleep")
                with patch("nova.realtime.START_AWAKE",True), patch("nova.config.GREET_ON_FIRST_LAUNCH",False), \
                        patch("nova.utils.session.get_session",return_value=None), \
                        patch("nova.realtime._wait_for_wake",return_value="stop"), \
                        patch("nova.realtime.model_ladder.apply"), patch("nova.realtime.print_status"), \
                        patch("nova.realtime.print_you"), patch("nova.utils.afk.note_voice_activity"), \
                        patch("nova.utils.afk.on_idle"), patch("nova.realtime.speak") as speak, \
                        patch("nova.realtime.listen_and_transcribe",return_value=result) as listen:
                    _conversation(phase1,Mock(),monitor)
                listen.assert_called_once()
                self.assertFalse(monitor._active())
                self.assertEqual(speak.call_count,1 if result else 0)
                self.assertEqual(state.snapshot().phase,"sleeping")

    def test_wake_wait_only_returns_on_detector_trigger(self):
        import numpy as np
        from nova.realtime import _wait_for_wake
        detector=Mock();detector.triggered.side_effect=[False,True]
        with patch("nova.realtime.sd.InputStream") as stream:
            stream.return_value.__enter__.return_value.read.return_value=(np.zeros((1280,1),dtype=np.int16),False)
            self.assertEqual(_wait_for_wake(detector),"wake")
        self.assertEqual(detector.triggered.call_count,2)

    def test_without_a_wake_model_ordinary_speech_is_ignored_until_explicit_wake(self):
        from nova.realtime import _wait_for_wake
        with patch("nova.realtime.listen_and_transcribe",side_effect=["read my screen","open Steam","hey Nova"]), \
                patch("nova.realtime.ask_gpt_stream") as brain:
            self.assertEqual(_wait_for_wake(None),"wake")
        brain.assert_not_called()

    def test_manual_sleep_without_a_detector_still_enters_the_sleep_wait(self):
        from nova.realtime import _conversation
        phase1=Mock();phase1.process.return_value=SimpleNamespace(cleaned_text="sleep")
        monitor=ProactiveMonitor()
        with patch("nova.config.GREET_ON_FIRST_LAUNCH",False), patch("nova.utils.session.get_session",return_value=None), \
                patch("nova.realtime._wait_for_wake",return_value="stop") as wait, \
                patch("nova.realtime.model_ladder.apply"), patch("nova.realtime.print_status"), \
                patch("nova.realtime.print_you"), patch("nova.utils.afk.note_voice_activity"), \
                patch("nova.realtime.speak"), patch("nova.realtime.listen_and_transcribe",return_value="sleep"):
            _conversation(phase1,None,monitor)
        wait.assert_called_once_with(None)
        self.assertFalse(monitor._active())


if __name__=="__main__":
    unittest.main()
