"""Window metadata must survive partial access to elevated processes."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
import psutil
from nova.utils.desktop import window_info


class DesktopTests(unittest.TestCase):
    def test_denied_executable_lookup_does_not_erase_task_manager_name(self):
        user = Mock()
        user.GetWindowTextLengthW.return_value = 12
        user.GetWindowTextW.side_effect = lambda hwnd, buffer, count: setattr(buffer, "value", "Task Manager")
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, pid: setattr(pid._obj, "value", 30)
        process = Mock()
        process.name.return_value = "Taskmgr.exe"
        process.exe.side_effect = psutil.AccessDenied(30)
        with patch("nova.utils.desktop.ctypes.windll", SimpleNamespace(user32=user)), patch("psutil.Process", return_value=process):
            info = window_info(1)
        self.assertEqual(info["process"], "Taskmgr.exe")
        self.assertEqual(info["title"], "Task Manager")
        self.assertEqual(info["executable"], "")


if __name__ == "__main__":
    unittest.main()
