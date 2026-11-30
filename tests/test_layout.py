"""Check dependencies and persistent paths after the package reorganization."""
import ast
import unittest
from pathlib import Path

from nova.config import PROJECT_ROOT, MEMORY_PATH, SESSION_PATH, PIPER_MODEL_PATH


class LayoutTests(unittest.TestCase):
    def test_all_internal_imports_resolve_to_files_in_the_new_package(self):
        for folder in ("nova", "scripts", "tests"):
            for path in (PROJECT_ROOT / folder).rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom):
                        modules = [node.module or ""]
                    elif isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    else:
                        continue
                    for module in modules:
                        if module == "nova" or module.startswith("nova."):
                            base = PROJECT_ROOT.joinpath(*module.split("."))
                            self.assertTrue(base.with_suffix(".py").is_file() or (base / "__init__.py").is_file(),
                                            f"{path.relative_to(PROJECT_ROOT)} references missing {module}")
                        self.assertNotIn(module.split(".")[0], {"brain", "skills", "utils", "tts", "stt", "wake", "config", "representation", "realtime"},
                                         f"Old import in {path.relative_to(PROJECT_ROOT)}: {module}")

    def test_existing_runtime_data_locations_were_preserved(self):
        self.assertEqual(Path(MEMORY_PATH).parent, PROJECT_ROOT / "data")
        self.assertEqual(Path(SESSION_PATH).parent, PROJECT_ROOT / "data")
        self.assertTrue(Path(PIPER_MODEL_PATH).is_absolute())
        from nova.skills.notes import _NOTES_FILE
        from nova.utils.proactive import _DATA_DIR
        from nova.utils.logs import NOVA_LOG_DIR
        self.assertEqual(_NOTES_FILE.parent, PROJECT_ROOT / "data")
        self.assertEqual(_DATA_DIR, PROJECT_ROOT / "data")
        self.assertEqual(NOVA_LOG_DIR, PROJECT_ROOT / "logs")

    def test_relocated_tools_and_gcc_adapter_exist(self):
        for path in ("scripts/models/bench_models.py", "scripts/models/fetch_model.py",
                     "scripts/models/pull_model.py", "scripts/models/list_models.py",
                     "scripts/models/download_vosk.py", "scripts/audio/test_mic.py",
                     "scripts/automation/set_gcc_lighting.ps1"):
            self.assertTrue((PROJECT_ROOT / path).is_file(), path)


if __name__ == "__main__":
    unittest.main()
