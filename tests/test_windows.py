import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
from nova.brain.fastpath import route_command
from nova.skills.windows import matching_windows, control_app_windows, _act, _activate
from nova.skills.apps import open_application, canonical_app, process_names_for_app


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

    def test_reported_phrases_route_without_old_conversation_context(self):
        for phrase, action in [("and minimize task manager.", "minimize"),
                               ("Minimize Task Manager.", "minimize"),
                               ("Maximize Task Manager.", "maximize"),
                               ("maximise the app task manager", "maximize")]:
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="done") as dispatch:
                self.assertEqual(route_command(phrase), ("done", False))
                dispatch.assert_called_once_with("control_app_windows", {"action": action, "app": "task manager"})

    def test_task_manager_and_hosted_app_names_resolve(self):
        task = {"hwnd": 3, "pid": 30, "process": "Taskmgr.exe", "title": "Task Manager"}
        with patch("nova.skills.windows.open_windows", return_value=[task]) as windows:
            self.assertEqual(matching_windows("task manager"), [task])
            self.assertEqual(matching_windows("taskmgr"), [task])
            windows.assert_called_with(include_utilities=True)
        task["process"] = ""
        with patch("nova.skills.windows.open_windows", return_value=[task]):
            self.assertEqual(matching_windows("task manager"), [task])
        self.assertIn("taskmgr.exe", process_names_for_app("task manager"))

    def test_open_reuses_window_and_never_launches_after_focus_failure(self):
        for message in ("Brought brave forward.", "brave is already open, but Windows blocked focus."):
            with patch("nova.skills.windows.activate_existing", return_value=message), patch("nova.skills.apps.subprocess.Popen") as launch, patch("nova.skills.apps.os.startfile") as shell:
                self.assertEqual(open_application({"app": "brave"}), message)
                launch.assert_not_called()
                shell.assert_not_called()

    def test_maximize_verifies_native_window_state(self):
        state = {"maximized": False}
        user = Mock()
        user.IsIconic.return_value = False
        user.IsZoomed.side_effect = lambda hwnd: state["maximized"]
        user.ShowWindowAsync.side_effect = lambda hwnd, command: state.update(maximized=(command == 3))
        with patch("nova.skills.windows.window_info", return_value=self.brave), patch("nova.skills.windows.ctypes.windll", SimpleNamespace(user32=user)):
            self.assertTrue(_act(self.brave, "maximize"))
            user.ShowWindowAsync.assert_called_once_with(1, 3)

    def test_failed_native_resize_is_not_reported_as_success(self):
        user = Mock()
        user.IsIconic.return_value = False
        user.IsZoomed.return_value = False
        with patch("nova.skills.windows.window_info", return_value=self.brave), patch("nova.skills.windows.ctypes.windll", SimpleNamespace(user32=user)), patch("nova.skills.windows.time.monotonic", side_effect=[0, 2]):
            self.assertFalse(_act(self.brave, "maximize"))

    def test_activating_maximized_window_does_not_restore_its_size(self):
        user = Mock()
        user.IsIconic.return_value = False
        user.GetForegroundWindow.return_value = 9
        user.GetWindowThreadProcessId.return_value = 30
        user.AttachThreadInput.return_value = True
        kernel = Mock()
        kernel.GetCurrentThreadId.return_value = 20
        with patch("nova.skills.windows.ctypes.windll", SimpleNamespace(user32=user, kernel32=kernel)):
            _activate(user, 1)
        user.ShowWindowAsync.assert_called_once_with(1, 5)
        self.assertEqual(user.AttachThreadInput.call_args_list[-1].args, (20, 30, False))


if __name__ == "__main__":
    unittest.main()
