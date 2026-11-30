"""Download the optional Vosk model into the path Nova actually uses."""
import argparse
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nova.config import VOSK_MODEL_PATH

MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=Path(VOSK_MODEL_PATH).parent)
    args = parser.parse_args()
    destination = args.destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / "vosk-model-small-en-us-0.15.zip"
    if not archive.exists():
        temporary = archive.with_suffix(".zip.part")
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        temporary.replace(archive)
    with zipfile.ZipFile(archive) as model:
        for item in model.infolist():
            target = (destination / item.filename).resolve()
            if not target.is_relative_to(destination):
                raise ValueError("The model archive contains an invalid path.")
        model.extractall(destination)
    print(f"Vosk model extracted to {destination}")


if __name__ == "__main__":
    main()
