import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import base64
import subprocess
import re
import sys
import os

from nova.brain.fastpath import route_command
from nova.skills.lighting import preset_metadata, set_light_mode, resolve_mode, _elevated_adapter


class LightingTests(unittest.TestCase):
    def setUp(self):
        # These tests exercise the adapter, never a real installed scheduled task.
        self.bridge = patch('nova.skills.lighting.run_preset', return_value=None)
        self.bridge.start()
        self.addCleanup(self.bridge.stop)

    def test_voice_phrases_skip_the_llm(self):
        phrases = {"Nova, change light mode to white": "white",
                   "preset 1": "white",
                   "preset 2": "aorus",
                   "preset 5": "lights off",
                   "preset one": "white",
                   "preset two": "aorus",
                   "preset five": "lights off",
                   "to preset 5": "lights off",
                   "to preset two": "aorus",
                   "change light mode to aorus": "aorus",
                   "change light mode to lights off": "lights off",
                   "lights off": "lights off",
                   "Turn off the lights.": "lights off",
                   "Change Eoris Lighting": "aorus",
                   "Switch preset to number 1.": "white",
                   "switch preset to number 2.": "aorus",
                   "switch preset to number 5.": "lights off",
                   "set lighting profile number two": "aorus",
                   "change light mode to preset number one": "white",
                   "switch to preset number five": "lights off",
                   "preset number five": "lights off"}
        phrases.update({"change lighting to preset 2": "aorus", "change to preset two": "aorus",
                        "change to preset one": "white", "select preset two": "aorus",
                        "preset too": "aorus", "change lighting to two": "aorus"})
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

    def test_model_tool_arguments_can_use_preset_numbers(self):
        self.assertEqual(resolve_mode("preset number 1"), "white")
        self.assertEqual(resolve_mode("2"), "aorus")
        self.assertEqual(resolve_mode("profile five"), "lights off")

    @patch("nova.skills.lighting.sys.platform", "win32")
    @patch("nova.skills.lighting._record_result")
    @patch("nova.skills.lighting.preset_metadata")
    def test_adapter_launcher_fits_windows_command_limit(self, metadata, record):
        result = SimpleNamespace(stdout=b'{"ok":true,"message":"Selected preset 2."}', stderr=b'', returncode=0)
        with patch("nova.skills.lighting.subprocess.run", return_value=result) as run:
            self.assertEqual(set_light_mode({"mode": "2"}), "Selected preset 2.")
        command = run.call_args.args[0]
        self.assertLess(len(subprocess.list2cmdline(command)), 4000)
        loader = base64.b64decode(command[-1]).decode("utf-16-le")
        self.assertIn("ReadAllText", loader)
        self.assertIn("set_gcc_lighting.ps1", loader)
        self.assertIn("-Mode 'aorus'", loader)

    @patch("nova.skills.lighting.sys.platform", "win32")
    @patch("nova.skills.lighting._record_result")
    @patch("nova.skills.lighting.preset_metadata")
    def test_launch_failure_preserves_the_real_error(self, metadata, record):
        with patch("nova.skills.lighting.subprocess.run", side_effect=OSError(206, "command too long")):
            reply = set_light_mode({"mode": "2"})
        self.assertIn("command too long", reply)
        self.assertNotIn("privilege", reply)
        self.assertFalse(record.call_args.args[1]["ok"])

    @patch("nova.skills.lighting.sys.platform", "win32")
    @patch("nova.skills.lighting._record_result")
    @patch("nova.skills.lighting.preset_metadata")
    def test_verified_privilege_mismatch_requests_only_rgb_elevation(self, metadata, record):
        result = SimpleNamespace(stdout=b'{"ok":false,"stage":"check GCC privileges","message":"GCC elevated"}', stderr=b'', returncode=1)
        with patch.dict("os.environ", {"GCC_ALLOW_ELEVATION": "1"}), \
             patch("nova.skills.lighting.subprocess.run", return_value=result), \
             patch("nova.skills.lighting._elevated_adapter", return_value={"ok": True, "message": "Selected preset 2."}) as helper:
            self.assertEqual(set_light_mode({"mode": "2"}), "Selected preset 2.")
        helper.assert_called_once()

    @patch("nova.skills.lighting.sys.platform", "win32")
    @patch("nova.skills.lighting._record_result")
    @patch("nova.skills.lighting.preset_metadata")
    def test_other_adapter_errors_never_request_elevation(self, metadata, record):
        result = SimpleNamespace(stdout=b'{"ok":false,"stage":"select RGB preset","message":"No profile"}', stderr=b'', returncode=1)
        with patch("nova.skills.lighting.subprocess.run", return_value=result), \
             patch("nova.skills.lighting._elevated_adapter") as helper:
            self.assertIn("No profile", set_light_mode({"mode": "2"}))
        helper.assert_not_called()

    def test_unspecified_light_command_asks_for_preset(self):
        with patch("nova.brain.fastpath.dispatch") as dispatch:
            for phrase in ("can you change the light", "change to preset", "switch to preset", "to preset", "preset"):
                self.assertIn("Which lighting preset", route_command(phrase)[0])
            dispatch.assert_not_called()

    def test_elevated_helper_stages_locally_and_reads_verified_result(self):
        script = Path(__file__).resolve().parents[1] / "scripts/automation/set_gcc_lighting.ps1"
        def elevated_run(args, **kwargs):
            launcher = base64.b64decode(args[-1]).decode("utf-16-le")
            self.assertIn("-Verb RunAs", launcher)
            self.assertLess(len(subprocess.list2cmdline(args)), 8000)
            child = base64.b64decode(re.search(r"'-EncodedCommand','([^']+)'", launcher)[1]).decode("utf-16-le")
            staged = Path(re.search(r"ReadAllText\('([^']+)'", child)[1])
            result = Path(re.search(r"-ResultPath '([^']+)'", child)[1])
            self.assertNotEqual(staged, script)
            self.assertEqual(staged.read_bytes(), script.read_bytes())
            self.assertTrue(result.exists())
            result.write_text('{"ok":true,"message":"Selected preset 2."}', encoding="utf-8-sig")
            return SimpleNamespace(returncode=0)
        with patch("nova.skills.lighting.subprocess.run", side_effect=elevated_run):
            response = _elevated_adapter(Path("powershell.exe"), script, "aorus", Path("GCC"))
        self.assertTrue(response["ok"])

    def test_cancelled_elevation_never_claims_a_lighting_change(self):
        script = Path(__file__).resolve().parents[1] / "scripts/automation/set_gcc_lighting.ps1"
        with patch("nova.skills.lighting.subprocess.run", return_value=SimpleNamespace(returncode=1)):
            response = _elevated_adapter(Path("powershell.exe"), script, "aorus", Path("GCC"))
        self.assertFalse(response["ok"])
        self.assertIn("not approved", response["message"])

    @unittest.skipUnless(sys.platform == "win32", "Windows adapter")
    def test_powershell_adapter_parses_and_reads_gcc_profile_text(self):
        adapter = Path(__file__).resolve().parents[1] / "scripts/automation/set_gcc_lighting.ps1"
        command = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$tokens=$null; $parseErrors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile('__ADAPTER__',[ref]$tokens,[ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
$definition=$ast.Find({param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Profile-Name'},$true)
Invoke-Expression $definition.Extent.Text
$item=[pscustomobject]@{Current=[pscustomobject]@{Name='Gigabyte.IC.Profile.ICFileInfoIndex'}}
$item | Add-Member ScriptMethod FindAll {
    param($scope,$condition)
    @([pscustomobject]@{Current=[pscustomobject]@{Name='2'}}, [pscustomobject]@{Current=[pscustomobject]@{Name='aorus'}}, [pscustomobject]@{Current=[pscustomobject]@{Name='R'}})
}
if ((Profile-Name $item) -ne 'aorus') { throw 'Profile text was not extracted from GCC data item.' }
$named=[pscustomobject]@{Current=[pscustomobject]@{Name='Preset 1: white'}}
if ((Profile-Name $named) -ne 'white') { throw 'Numbered preset label was not normalized.' }
""".replace("__ADAPTER__", str(adapter).replace("'", "''"))
        executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
        result = subprocess.run([str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
