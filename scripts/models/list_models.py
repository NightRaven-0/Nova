"""List local Ollama models; cloud listing requires an explicit --cloud flag."""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", action="store_true")
    args = parser.parse_args()
    from nova.config import OLLAMA_BASE_URL, OPENAI_API_KEY
    if args.cloud:
        from openai import OpenAI
        for model in OpenAI(api_key=OPENAI_API_KEY).models.list():
            print(model.id)
    else:
        root = OLLAMA_BASE_URL.rstrip("/").removesuffix("/v1")
        with urllib.request.urlopen(root + "/api/tags", timeout=5) as response:
            for model in json.load(response).get("models", []):
                print(model["name"])


if __name__ == "__main__":
    main()
