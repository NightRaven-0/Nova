import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.brain.fastpath import route_command
from nova.skills.lighting import preset_metadata, set_light_mode


class LightingTests(unittest.TestCase):
    def test_voice_phrases_skip_the_llm(self):
        phrases = {"Nova, change light mode to white": "white",
                   "change light mode to aorus": "aorus",
                   "change light mode to lights off": "lights off",
                   "lights off": "lights off"}
        for phrase, mode in phrases.items():
            with self.subTest(phrase=phrase), patch("nova.brain.fastpath.dispatch", return_value="selected") as dispatch:
                self.assertEqual(route_command(phrase), ("selected", False))
                dispatch.assert_called_once_with("set_light_mode", {"mode": mode})

    def test_preset_numbers_are_zero_based_in_gcc_files(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "RGBMotherboard"
            folder.mkdir()
            (folder / "index.xml").write_text("<ArrayOfICFileInfoIndex>" + "".join(
                f"<ICFileInfoIndex><KeyIndex>{key}</KeyIndex><Description>{label}</Description></ICFileInfoIndex>"
                for key, label in [(0, "white"), (1, "aorus"), (4, "off")]) + "</ArrayOfICFileInfoIndex>")
            self.assertEqual(preset_metadata(directory, "white")["number"], 1)
            self.assertEqual(preset_metadata(directory, "aorus")["key"], 1)
            self.assertEqual(preset_metadata(directory, "lights off")["number"], 5)

    def test_renamed_or_reordered_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "RGBMotherboard"
            folder.mkdir()
            (folder / "index.xml").write_text("<ArrayOfICFileInfoIndex><ICFileInfoIndex><KeyIndex>0</KeyIndex><Description>other</Description></ICFileInfoIndex></ArrayOfICFileInfoIndex>")
            with self.assertRaises(ValueError):
                preset_metadata(directory, "white")

    def test_unknown_lighting_mode_never_launches_automation(self):
        with patch("nova.skills.lighting.subprocess.run") as run:
            self.assertIn("Choose", set_light_mode({"mode": "overclock"}))
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
