"""The unprivileged bridge client must require a fresh, matching execution receipt."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nova.utils import lighting_bridge as bridge


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root_patch = patch.object(bridge, "BRIDGE_ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.sid = "S-1-5-21-123-456-789-1001"
        self.manifest = {"protocol": 1, "user_sid": self.sid,
                         "tasks": {"aorus": f"Nova RGB {self.sid} preset 2"}}
        self.path = self.root / "status/aorus.json"

    def install(self):
        (self.root / "installation.json").write_text(json.dumps(self.manifest))
        self.path.parent.mkdir(exist_ok=True)

    def test_missing_installation_uses_normal_adapter(self):
        with patch.object(bridge.subprocess, "run") as run:
            self.assertIsNone(bridge.run_preset("aorus"))
        run.assert_not_called()

    def test_new_matching_receipt_confirms_actual_action(self):
        self.install()
        self.path.write_text(json.dumps({"run_id": "a" * 32, "mode": "aorus", "ok": True, "message": "old"}))
        def task(args, **kwargs):
            self.assertEqual(args[1:], ["/Run", "/TN", f"Nova RGB {self.sid} preset 2"])
            self.path.write_text(json.dumps({"run_id": "b" * 32, "mode": "aorus", "ok": True,
                                             "message": "Selected preset 2. GCC minimized.", "window_minimized": True}))
            return SimpleNamespace(returncode=0)
        with patch.object(bridge.subprocess, "run", side_effect=task):
            result = bridge.run_preset("aorus")
        self.assertTrue(result["ok"])
        self.assertEqual(result["via"], "scheduled bridge")
        self.assertTrue(result["window_minimized"])

    def test_old_receipt_never_claims_success(self):
        self.install()
        self.path.write_text(json.dumps({"run_id": "a" * 32, "mode": "aorus", "ok": True, "message": "old"}))
        with patch.object(bridge.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
             patch.object(bridge.time, "monotonic", side_effect=[0, 1, 91]), patch.object(bridge.time, "sleep"):
            result = bridge.run_preset("aorus")
        self.assertFalse(result["ok"])
        self.assertIn("haven't verified", result["message"])

    def test_task_refusal_is_reported_without_uac_retry(self):
        self.install()
        with patch.object(bridge.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            result = bridge.run_preset("aorus")
        self.assertFalse(result["ok"])
        self.assertIn("refused", result["message"])

    def test_unknown_task_name_cannot_execute(self):
        self.manifest["tasks"]["aorus"] = "unrelated administrator task"
        self.install()
        with patch.object(bridge.subprocess, "run") as run:
            result = bridge.run_preset("aorus")
        self.assertFalse(result["ok"])
        run.assert_not_called()

    def test_receipt_for_other_preset_is_rejected(self):
        self.install()
        def task(*args, **kwargs):
            self.path.write_text(json.dumps({"run_id": "b" * 32, "mode": "white", "ok": True, "message": "wrong preset"}))
            return SimpleNamespace(returncode=0)
        with patch.object(bridge.subprocess, "run", side_effect=task), \
             patch.object(bridge.time, "monotonic", side_effect=[0, 1, 91]), patch.object(bridge.time, "sleep"):
            self.assertFalse(bridge.run_preset("aorus")["ok"])


if __name__ == "__main__":
    unittest.main()
