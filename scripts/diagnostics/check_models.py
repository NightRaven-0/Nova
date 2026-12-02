"""Probe local chat responses without executing tools or changing Nova's memory."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from openai import OpenAI, Timeout
from nova.config import OLLAMA_BASE_URL, OLLAMA_READ_TIMEOUT_S
from nova.brain.gpt_llm import _NO_THINKING


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", help="Installed Ollama tags to probe in order")
    args = parser.parse_args()
    client = OpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama", max_retries=0,
                    timeout=Timeout(OLLAMA_READ_TIMEOUT_S, connect=3, read=OLLAMA_READ_TIMEOUT_S))
    for tag in args.models:
        start = time.monotonic()
        print(f"Probing {tag}...", flush=True)
        try:
            response = client.chat.completions.create(
                model=tag, messages=[{"role": "user", "content": "Reply with only OK."}],
                max_tokens=8, extra_body=_NO_THINKING)
            result = {"model": tag, "ok": True, "reply": response.choices[0].message.content}
        except Exception as exc:
            result = {"model": tag, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        result["seconds"] = round(time.monotonic() - start, 2)
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
