"""Power tests use injected timers and executors; no real sleep or shutdown."""
from contextlib import nullcontext
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

from nova.brain.fastpath import route_command
from nova.utils.cli import is_exit_command, is_sleep_command
from nova.utils.power import PowerController, normalize_code
from nova.utils import windows_power


class FakeTimer:
    def __init__(self, seconds, callback):
        self.seconds, self.callback = seconds, callback
        self.cancelled = False
        self.daemon = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        self.callback()


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.timers = []
        self.execute, self.checkpoint, self.publish = Mock(), Mock(), Mock()
        def timer(seconds, callback):
            item = FakeTimer(seconds, callback)
            self.timers.append(item)
            return item
        self.power = PowerController(executor=self.execute, checkpoint=self.checkpoint, publish=self.publish,
                                     timer_factory=timer, clock=lambda: self.now, code_factory=lambda: "1234")

    def test_request_requires_separate_code_and_never_executes(self):
        reply = self.power.request("shutdown")
        self.assertIn("confirm shutdown 1 2 3 4", reply)
        self.assertIn("60 seconds", reply)
        self.execute.assert_not_called()
        self.assertEqual(self.power.pending["phase"], "confirmation")
        self.assertEqual(self.timers[-1].seconds, 45)

    def test_plain_confirmation_cannot_execute(self):
        self.power.request("shutdown")
        self.assertIn("four digits", self.power.confirm("shutdown", ""))
        self.assertEqual(self.power.pending["phase"], "confirmation")
        self.execute.assert_not_called()

    def test_confirmation_starts_countdown_and_checkpoints_before_execution(self):
        events = []
        self.checkpoint.side_effect = lambda: events.append("checkpoint")
        self.execute.side_effect = lambda action: events.append(action)
        self.power.request("shutdown")
        self.power.confirm("shutdown", "one two three four")
        self.assertEqual(self.timers[-1].seconds, 60)
        self.execute.assert_not_called()
        self.timers[-1].fire()
        self.assertEqual(events, ["checkpoint", "shutdown"])
        self.assertFalse(self.power.needs_polling())

    def test_cancellation_invalidates_even_a_racing_timer_callback(self):
        self.power.request("shutdown")
        self.power.confirm("shutdown", "1234")
        timer = self.timers[-1]
        self.assertIn("Cancelled", self.power.cancel())
        timer.fire()
        self.execute.assert_not_called()
        self.assertTrue(timer.cancelled)

    def test_shutdown_now_skips_minute_but_still_requires_code(self):
        self.power.request("shutdown", immediate=True)
        self.execute.assert_not_called()
        self.power.confirm("shutdown", "1234")
        self.assertLessEqual(self.timers[-1].seconds, 2)
        self.timers[-1].fire()
        self.execute.assert_called_once_with("shutdown")

    def test_expired_and_replayed_confirmations_cannot_execute(self):
        self.power.request("sleep")
        self.now += 46
        self.assertIn("expired", self.power.confirm("sleep", "1234"))
        self.assertIn("no active", self.power.confirm("sleep", "1234"))
        self.execute.assert_not_called()

    def test_wrong_action_or_three_bad_codes_cannot_execute(self):
        self.power.request("sleep")
        self.assertIn("pending request is sleep", self.power.confirm("shutdown", "1234"))
        for _ in range(3):
            self.power.confirm("sleep", "9876")
        self.assertIsNone(self.power.pending)
        self.execute.assert_not_called()

    def test_replaced_request_cannot_run_old_callback(self):
        self.power.request("shutdown")
        self.power.confirm("shutdown", "1234")
        old = self.timers[-1]
        self.power.request("sleep")
        old.fire()
        self.execute.assert_not_called()
        self.assertEqual(self.power.pending["action"], "sleep")

    def test_checkpoint_failure_prevents_actual_power_action(self):
        self.checkpoint.side_effect = OSError("disk unavailable")
        self.power.request("shutdown", immediate=True)
        self.power.confirm("shutdown", "1234")
        self.timers[-1].fire()
        self.execute.assert_not_called()
        self.assertIn("disk unavailable", self.power.drain_notices()[0])
        self.assertIn("couldn't shutdown", self.power.status())

    def test_os_failure_is_reported_instead_of_claiming_success(self):
        self.execute.side_effect = OSError("privilege not held")
        self.power.request("sleep")
        self.power.confirm("sleep", "1234")
        self.timers[-1].fire()
        self.assertIn("privilege not held", self.power.drain_notices()[0])

    def test_custom_timer_and_status_track_real_remaining_time(self):
        self.power.request("shutdown", delay_s=300)
        self.power.confirm("shutdown", "1234")
        self.now += 10
        self.assertIn("290 seconds", self.power.status())

    def test_spoken_digits_accept_whisper_variants_without_guessing_words(self):
        for value in ("1234", "1 2 3 4", "one two three four", "1,234"):
            self.assertEqual(normalize_code(value), "1234")
        self.assertEqual(normalize_code("oh five too for"), "0524")
        self.assertEqual(normalize_code("please use 1234"), "")


class PowerRoutingTests(unittest.TestCase):
    def test_entire_voice_to_skill_pipeline_with_mocked_final_power_action(self):
        for phrase, action, seconds in (("set the computer to sleep", "sleep", 2),
                                        ("shutdown", "shutdown", 60), ("shutdown now", "shutdown", 2)):
            executor = Mock()
            controller = PowerController(executor=executor, checkpoint=Mock(), publish=Mock(),
                                         code_factory=lambda: "1234", timer_factory=lambda delay, callback: FakeTimer(delay, callback))
            with self.subTest(phrase=phrase), patch("nova.utils.power.controller", controller), \
                 patch("nova.skills.system.sys.platform", "win32"):
                self.assertIn("confirm", route_command(phrase)[0])
                self.assertIn("confirmed", route_command(f"confirm {action} 1 2 3 4")[0])
                self.assertEqual(controller.timer.seconds, seconds)
                executor.assert_not_called()
                controller.timer.fire()
                executor.assert_called_once_with(action)

    def test_sleep_phrases_execute_directly(self):
        for phrase in ("Set the computer to sleep", "put my pc to sleep", "sleep the computer", "suspend my pc"):
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="code requested") as dispatch:
                self.assertEqual(route_command(phrase), ("code requested", False))
                dispatch.assert_called_once_with("power_control", {"action": "sleep"})
                self.assertFalse(is_sleep_command(phrase))

    def test_shutdown_now_preserves_now_before_normalization(self):
        for phrase in ("shutdown now", "shutdown now please", "Nova, shut down my computer right now."):
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="code requested") as dispatch:
                route_command(phrase)
                dispatch.assert_called_once_with("power_control", {"action": "shutdown", "now": True})

    def test_shutdown_is_not_an_assistant_exit_command(self):
        for phrase in ("shutdown", "shut down", "power off", "turn off"):
            self.assertFalse(is_exit_command(phrase))
            with patch("nova.brain.fastpath.dispatch", return_value="code requested") as dispatch:
                route_command(phrase)
                dispatch.assert_called_once_with("power_control", {"action": "shutdown", "now": False})

    def test_custom_shutdown_timer_is_not_a_generic_reminder(self):
        for phrase in ("shutdown in five minutes", "set a shutdown timer for five minutes"):
            with patch("nova.brain.fastpath.dispatch", return_value="code requested") as dispatch:
                route_command(phrase)
                dispatch.assert_called_once_with("power_control", {"action": "shutdown", "delay_seconds": 300})

    def test_confirmation_is_only_the_local_controller_not_a_model_tool(self):
        with patch("nova.skills.system.confirm_power_action", return_value="confirmed") as confirm:
            self.assertEqual(route_command("confirm shutdown one two three four"), ("confirmed", False))
        confirm.assert_called_once_with("shutdown", "one two three four")

    def test_cancel_and_status_execute_directly(self):
        for phrase, action in (("cancel", "cancel"), ("cancel shutdown", "cancel"), ("abort sleep", "cancel"),
                               ("how long until shutdown", "status")):
            with patch("nova.brain.fastpath.dispatch", return_value="done") as dispatch:
                route_command(phrase)
                dispatch.assert_called_once_with("power_control", {"action": action})


@unittest.skipUnless(sys.platform == "win32", "Windows native backend")
class NativePowerTests(unittest.TestCase):
    def test_sleep_enables_required_privilege_and_checks_success(self):
        dll = SimpleNamespace(SetSuspendState=Mock(return_value=1))
        with patch.object(windows_power, "shutdown_privilege", return_value=nullcontext()) as privilege, \
             patch.object(windows_power.ctypes, "WinDLL", return_value=dll):
            windows_power.execute("sleep")
        privilege.assert_called_once()
        dll.SetSuspendState.assert_called_once_with(False, False, False)

    def test_sleep_failure_is_not_reported_as_success(self):
        dll = SimpleNamespace(SetSuspendState=Mock(return_value=0))
        with patch.object(windows_power, "shutdown_privilege", return_value=nullcontext()), \
             patch.object(windows_power.ctypes, "WinDLL", return_value=dll), \
             patch.object(windows_power.ctypes, "get_last_error", return_value=1314):
            with self.assertRaises(OSError):
                windows_power.execute("sleep")

    def test_shutdown_and_restart_do_not_force_close_apps(self):
        for action, flag in (("shutdown", "/s"), ("restart", "/r")):
            with patch.object(windows_power.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                windows_power.execute(action)
            self.assertEqual(run.call_args.args[0][1:], [flag, "/t", "0"])
            self.assertNotIn("/f", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
