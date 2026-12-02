import unittest
from unittest.mock import patch

from nova.utils.elevation import elevate_on_start


class ElevationTests(unittest.TestCase):
    @patch("nova.utils.elevation.os.name", "nt")
    def test_one_elevated_launch_preserves_arguments(self):
        with patch("nova.utils.elevation.is_admin", return_value=False), \
             patch("nova.utils.elevation.launch_elevated") as launch:
            self.assertTrue(elevate_on_start("project", ["--no-overlay"]))
        launch.assert_called_once_with("project", ["--no-overlay"])

    @patch("nova.utils.elevation.os.name", "nt")
    def test_elevated_child_does_not_prompt_again(self):
        with patch("nova.utils.elevation.is_admin", return_value=True), \
             patch("nova.utils.elevation.launch_elevated") as launch:
            self.assertFalse(elevate_on_start("project", []))
        launch.assert_not_called()

    @patch("nova.utils.elevation.os.name", "nt")
    def test_explicit_opt_out_never_prompts(self):
        with patch("nova.utils.elevation.launch_elevated") as launch:
            self.assertFalse(elevate_on_start("project", ["--no-admin"]))
            self.assertFalse(elevate_on_start("project", [], enabled=False))
        launch.assert_not_called()
