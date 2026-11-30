"""Download recovery and exact byte-range validation, without external network."""
import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.models import fetch_model as fetch


class Response(io.BytesIO):
    def __init__(self, data, start, end, total, status=206):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Range": f"bytes {start}-{end}/{total}"}


class DownloadTests(unittest.TestCase):
    def test_adopts_recorded_ollama_ranges_without_touching_original(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "sha256-test"
            original = Path(str(target) + "-partial")
            original.write_bytes(b"abcd0000ijkl0000")
            for index, (offset, completed) in enumerate([(0, 4), (8, 4)]):
                Path(str(original) + f"-{index}").write_text(json.dumps({"Offset": offset, "Size": 8, "Completed": completed}))
            fetch._adopt_ollama_partial(str(target), 16)
            self.assertEqual(original.read_bytes(), b"abcd0000ijkl0000")
            self.assertEqual(Path(str(target) + ".part").read_bytes(), b"abcd\0\0\0\0ijkl\0\0\0\0")
            parts = fetch._load_parts(str(target) + ".status.json", 16, streams=1)
            self.assertEqual([(p.start, p.done) for p in parts], [(0, 4), (8, 4)])

    def test_worker_resumes_at_last_durable_byte_after_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "part"
            target.write_bytes(b"abcdefgh" + b"\0" * 8)
            part = fetch.Part(0, 15, done=8)
            stop = threading.Event()
            requests = []
            def open_range(request, **kwargs):
                requests.append(request.headers["Range"])
                if len(requests) == 1:
                    raise TimeoutError()
                return Response(b"ijklmnop", 8, 15, 16)
            with patch.object(fetch.urllib.request, "urlopen", side_effect=open_range), patch.object(stop, "wait", return_value=False):
                fetch._worker("https://example.com/blob", str(target), part, stop)
            self.assertEqual(requests, ["bytes=8-15", "bytes=8-15"])
            self.assertEqual(target.read_bytes(), b"abcdefghijklmnop")
            self.assertTrue(part.complete)

    def test_server_ignoring_range_cannot_overwrite_saved_data(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "part"
            original = b"abcdefgh" + b"\0" * 8
            target.write_bytes(original)
            part, stop = fetch.Part(0, 15, done=8), threading.Event()
            def retry(_):
                stop.set()
            with patch.object(fetch.urllib.request, "urlopen", return_value=Response(b"abcdefghijklmnop", 0, 15, 16, status=200)), patch.object(stop, "wait", side_effect=retry):
                fetch._worker("https://example.com/blob", str(target), part, stop)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(part.done, 8)

    def test_complete_blob_requires_matching_sha256(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "blob"
            target.write_bytes(b"good")
            self.assertTrue(fetch.download("unused", str(target), 4, hashlib.sha256(b"good").hexdigest(), 1))
            with self.assertRaises(ValueError):
                fetch.download("unused", str(target), 4, hashlib.sha256(b"bad!").hexdigest(), 1)


if __name__ == "__main__":
    unittest.main()
