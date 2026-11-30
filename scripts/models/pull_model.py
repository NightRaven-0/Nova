"""Resumable Ollama pull with quiet progress and a durable status file."""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nova.config import OLLAMA_BASE_URL, PROJECT_ROOT
from nova.utils.state import atomic_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", nargs="?", default="qwen3.5:2b")
    args = parser.parse_args()
    root = OLLAMA_BASE_URL.rstrip("/").removesuffix("/v1")
    status_path = PROJECT_ROOT / "data" / "model-download.json"
    last_update = 0
    for attempt in range(1, 9):
        try:
            request = urllib.request.Request(root + "/api/pull", data=json.dumps({"model": args.model, "stream": True}).encode(),
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=90) as response:
                for line in response:
                    progress = json.loads(line)
                    if progress.get("error"):
                        raise RuntimeError(progress["error"])
                    if time.monotonic() - last_update > 10 or progress.get("status") == "success":
                        state = {"model": args.model, "attempt": attempt, "updated": time.time(), **progress}
                        atomic_json(status_path, state)
                        total = progress.get("total", 0)
                        percent = 100 * progress.get("completed", 0) / total if total else None
                        print(f"{args.model}: {progress.get('status')}" + (f" {percent:.1f}%" if percent is not None else ""), flush=True)
                        last_update = time.monotonic()
                    if progress.get("status") == "success":
                        return 0
        except Exception as exc:
            # Signed CDN URLs can contain credentials; report the error class only.
            state = {"model": args.model, "attempt": attempt, "updated": time.time(),
                     "status": "retrying", "error": type(exc).__name__}
            atomic_json(status_path, state)
            print(f"Pull interrupted ({type(exc).__name__}); resuming attempt {attempt + 1}.", flush=True)
            time.sleep(5)
    atomic_json(status_path, {"model": args.model, "status": "failed", "updated": time.time()})
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
