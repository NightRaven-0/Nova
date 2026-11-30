import unittest
from unittest.mock import patch
from utils import afk
from utils.afk_replies import AfkReplyMonitor
from skills import messages


class ActivityTests(unittest.TestCase):
    def setUp(self):
        afk._last_input_tick = afk._synthetic_tick = None
        afk._last_voice = 0
        afk._last_physical = 1000

    def test_mouse_keyboard_idle_controls_afk_even_if_voice_asleep(self):
        with patch("utils.afk.time.monotonic", return_value=1000), patch("utils.afk._input_clock", return_value=(1, 299)):
            self.assertFalse(afk.is_afk())
        with patch("utils.afk.time.monotonic", return_value=1002), patch("utils.afk._input_clock", return_value=(1, 301)):
            self.assertTrue(afk.is_afk())
        with patch("utils.afk.time.monotonic", return_value=1003), patch("utils.afk._input_clock", return_value=(2, 0)):
            self.assertFalse(afk.is_afk())

    def test_voice_returns_user_from_afk(self):
        with patch("utils.afk.time.monotonic", return_value=1000), patch("utils.afk._input_clock", return_value=(1, 600)), patch("utils.afk.on_active"):
            self.assertTrue(afk.is_afk())
            afk.note_voice_activity()
            self.assertFalse(afk.is_afk())

    def test_own_typing_does_not_end_afk(self):
        with patch("utils.afk.time.monotonic", return_value=1000), patch("utils.afk._input_clock", return_value=(1, 600)):
            self.assertTrue(afk.is_afk())
        with patch("utils.afk.time.monotonic", return_value=1001), patch("utils.afk._input_clock", return_value=(2, 0)):
            afk.note_synthetic_input()
            self.assertTrue(afk.is_afk())

    def test_unavailable_activity_signal_never_authorizes_auto_reply(self):
        with patch("utils.afk._input_clock", return_value=None):
            self.assertFalse(afk.is_afk())


class AfkReplyTests(unittest.TestCase):
    def setUp(self):
        self.window = {"hwnd": 1, "pid": 2, "process": "Discord.exe", "title": "Alex - Discord"}
        self.monitor = AfkReplyMonitor()
        self.patches = [patch("utils.afk_replies.AFK_REPLY_CONTACTS", {"alex"}),
                        patch("utils.afk_replies.AFK_SELF_NAME", "Me"),
                        patch("utils.afk_replies.window_info", return_value=self.window)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_no_replies_while_user_present(self):
        with patch("utils.afk.is_afk", return_value=False), patch("utils.afk_replies.read_discord_message") as read:
            self.monitor.check()
            read.assert_not_called()

    def test_baseline_is_not_replied_to_then_new_incoming_gets_one_reply(self):
        with patch("utils.afk.is_afk", return_value=True), patch("utils.afk_replies.read_discord_message", side_effect=[
            {"id": "1", "author": "Alex", "text": "old"},
            {"id": "2", "author": "Alex", "text": "new"},
            {"id": "3", "author": "Alex", "text": "another"},
        ]), patch("skills.messages.send_afk_reply", return_value="AFK reply sent.") as send:
            self.monitor.check()
            send.assert_not_called()
            self.monitor.check()
            self.monitor.check()
            send.assert_called_once()

    def test_own_message_is_ignored(self):
        with patch("utils.afk.is_afk", return_value=True), patch("utils.afk_replies.read_discord_message", side_effect=[
            {"id": "1", "author": "Alex", "text": "old"},
            {"id": "2", "author": "Me", "text": "my reply"},
        ]), patch("skills.messages.send_afk_reply") as send:
            self.monitor.check()
            self.monitor.check()
            send.assert_not_called()

    def test_unapproved_conversation_is_ignored(self):
        with patch("utils.afk.is_afk", return_value=True), patch("utils.afk_replies.AFK_REPLY_CONTACTS", {"someone else"}), patch("utils.afk_replies.read_discord_message") as read:
            self.monitor.check()
            read.assert_not_called()

    def test_returning_before_delivery_prevents_any_typing(self):
        with patch("utils.afk.is_afk", return_value=False), patch("skills.typing._send_text_windows") as type_text:
            result = messages.send_afk_reply("away", self.window, "2", lambda _: {"id": "2"})
            self.assertIn("cancelled", result)
            type_text.assert_not_called()

    def test_returning_during_preparation_prevents_typing(self):
        with patch("utils.afk.is_afk", side_effect=[True, False]), patch("skills.messages.window_info", return_value=self.window), patch("skills.messages.focused_editor", return_value={"id": "editor", "value": ""}), patch("skills.typing._send_text_windows") as type_text:
            result = messages.send_afk_reply("away", self.window, "2", lambda _: {"id": "2"})
            self.assertIn("cancelled", result)
            type_text.assert_not_called()

    def test_afk_send_verifies_contents_and_marks_own_input(self):
        with patch("utils.afk.is_afk", return_value=True), patch("skills.messages.window_info", return_value=self.window), patch("skills.messages.focused_editor", side_effect=[{"id": "editor", "value": ""}, {"id": "editor", "value": "away"}]), patch("skills.typing._send_text_windows", return_value=4), patch("skills.typing._press_enter_windows") as enter, patch("utils.afk.note_synthetic_input") as synthetic:
            result = messages.send_afk_reply("away", self.window, "2", lambda _: {"id": "2"})
            self.assertEqual(result, "AFK reply sent.")
            enter.assert_called_once()
            self.assertEqual(synthetic.call_count, 2)


if __name__ == "__main__":
    unittest.main()
