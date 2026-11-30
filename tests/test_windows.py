import unittest
from unittest.mock import patch
from nova.brain.fastpath import route_command
from nova.skills.windows import matching_windows, control_app_windows


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.brave = {"hwnd": 1, "pid": 10, "process": "brave.exe", "title": "Discord web page - Brave"}
        self.discord = {"hwnd": 2, "pid": 20, "process": "Discord.exe", "title": "Alex - Discord"}

    def test_named_app_matches_process_not_arbitrary_window_title(self):
        with patch("nova.skills.windows.open_windows", return_value=[self.brave, self.discord]):
            self.assertEqual(matching_windows("discord"), [self.discord])

    def test_current_window_is_supported(self):
        with patch("nova.skills.windows.window_info", return_value=self.brave):
            self.assertEqual(matching_windows("current window"), [self.brave])

    def test_close_uses_window_action_and_reports_request(self):
        with patch("nova.skills.windows.matching_windows", return_value=[self.discord]), patch("nova.skills.windows._act", return_value=True) as action:
            result = control_app_windows({"action": "close", "app": "discord"})
        action.assert_called_once_with(self.discord, "close")
        self.assertIn("Requested closing", result)

    def test_missing_app_does_not_send_window_actions(self):
        with patch("nova.skills.windows.matching_windows", return_value=[]), patch("nova.skills.windows._act") as action:
            self.assertIn("couldn't find", control_app_windows({"action": "close", "app": "missing"}))
            action.assert_not_called()

    def test_commands_skip_the_model(self):
        for phrase, action, app in [("minimize brave", "minimize", "brave"),
                                    ("close discord", "close", "discord"),
                                    ("minimise this window", "minimize", "this window"),
                                    ("close the app steam", "close", "steam"),
                                    ("restore brave", "restore", "brave")]:
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="done") as dispatch:
                self.assertEqual(route_command(phrase), ("done", False))
                dispatch.assert_called_once_with("control_app_windows", {"action": action, "app": app})


if __name__ == "__main__":
    unittest.main()
