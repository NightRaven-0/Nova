"""Checkpointed model download, followed by Ollama registration; retries timeouts."""
import argparse
import itertools
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nova.config import OLLAMA_BASE_URL, PROJECT_ROOT
from nova.utils.state import atomic_json
from scripts.models.fetch_model import from_ollama


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", nargs="?", default="qwen3.5:2b")
    parser.add_argument("--models-dir", default=os.getenv("OLLAMA_MODELS", r"Z:\ollama\models"))
    parser.add_argument("--streams", type=int, default=4)
    args = parser.parse_args()
    root = OLLAMA_BASE_URL.rstrip("/").removesuffix("/v1")
    status_path = PROJECT_ROOT / "data" / "model-download.json"
    state = {"model": args.model, "status": "starting", "pid": os.getpid()}

    def report(progress):
        state.update(progress, updated=time.time())
        atomic_json(status_path, state)

    try:
        report({"status": "reading manifest"})
        if not from_ollama(args.model, max(1, args.streams), args.models_dir, progress=report):
            report({"status": "paused"})
            return 1
        from nova.brain.gpt_llm import ensure_ollama
        ensure_ollama()
        for attempt in itertools.count(1):
            try:
                report({"status": "registering with Ollama", "attempt": attempt})
                request = urllib.request.Request(root + "/api/pull", data=json.dumps({"model": args.model, "stream": True}).encode(),
                                                 headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=90) as response:
                    for line in response:
                        progress = json.loads(line)
                        if progress.get("error"):
                            raise RuntimeError(progress["error"])
                        if progress.get("status") == "success":
                            report({"status": "success"})
                            print(f"{args.model}: downloaded, SHA256 verified, and registered with Ollama.", flush=True)
                            return 0
            except Exception as exc:
                report({"status": "retrying registration", "error": type(exc).__name__})
                print(f"Registration interrupted ({type(exc).__name__}); retrying. Model bytes are preserved.", flush=True)
                time.sleep(min(5 * attempt, 30))
    except KeyboardInterrupt:
        report({"status": "paused"})
        print("Paused. Rerun this command to resume the saved byte ranges.", flush=True)
        return 1
    except Exception as exc:
        report({"status": "failed", "error": type(exc).__name__})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
