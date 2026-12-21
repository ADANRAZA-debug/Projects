"""Recreate only the pinned research sample. Never silently substitute changed files."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageOps
from benchmarks.remote_zip import RemoteZip

MANIFEST = Path(__file__).resolve().parents[1] / "artifacts/gpu-automation/kaggle-paired-manifest.json"
DIGEST = "50fc47d4e549e3365dda3e85f8ed56e9c3466228dfa4e57af2bfe95f53e51aba"


def restore(folder):
    data = MANIFEST.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unexpected sample manifest")
    sample = json.loads(data)
    folder.mkdir(parents=True, exist_ok=True)
    archives = {}
    with ExitStack() as resources:
        for item in sample["entries"]:
            path = folder / item["file"]
            if path.exists():
                payload = path.read_bytes()
            else:
                name = item["archive"]
                if name not in archives:
                    url = f"https://huggingface.co/datasets/{sample['dataset']}/resolve/{sample['revision']}/{name}"
                    archives[name] = resources.enter_context(ZipFile(RemoteZip(url)))
                raw = archives[name].read(item["archive_member"])
                if sha256(raw).hexdigest() != item["source_sha256"]:
                    raise ValueError("Source digest mismatch")
                with Image.open(BytesIO(raw)) as photo:
                    image = ImageOps.exif_transpose(photo).convert("RGB")
                    image.thumbnail((384, 384), Image.Resampling.LANCZOS)
                    encoded = BytesIO()
                    image.save(encoded, format="JPEG", quality=85, optimize=True)
                    payload = encoded.getvalue()
            if sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError(f"{path} differs from the frozen JPEG. Check cache and Pillow version (13.0.0).")
            if not path.exists():
                path.write_bytes(payload)
    destination = folder / "manifest.json"
    if destination.exists() and destination.read_bytes() != data:
        raise ValueError("Different manifest in cache")
    if not destination.exists():
        destination.write_bytes(data)
    print("Verified all twelve candidate hashes in", folder.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    restore(parser.parse_args().directory)

