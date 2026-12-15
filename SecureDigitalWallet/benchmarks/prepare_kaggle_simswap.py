"""Freeze a distinct, balanced CelebA-HQ SimSwap sample before inference."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

from PIL import Image, ImageOps

from backend.fingerprint import compute_phash
from backend.kaggle_gpu import MAX_IMAGE_BYTES
from benchmarks.compare_face_swap_models import RemoteZip


DATASET = "Sumsub/Swappir"
REVISION = "02bf824fdd87577979105718d066d30aae780dca"
ARCHIVES = {"swap": "GPEN_CelebA_HQ_SimSwap.zip", "real": "GPEN_CelebA_HQ.zip"}
MEMBERS = {"swap": re.compile(r"GPEN_SimSwap/(?:male|female)_(\d+)_TO_(\d+)_GPEN\.jpg"),
           "real": re.compile(r"GPEN_real/(\d+)_GPEN\.jpg")}
SEED = "cs426-cross-dataset-simswap-20261215-v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def select(directory, previous, *, seed=SEED, excluded_ids=()):
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / "manifest.json"
    if manifest_path.exists():
        raise SystemExit("The holdout is already frozen.")
    prior_bytes = [path.read_bytes() for folder in previous for path in folder.glob("*.jpg")]
    prior_hashes = {digest(payload) for payload in prior_bytes}
    fingerprints = [int(compute_phash(BytesIO(payload)), 16) for payload in prior_bytes]
    entries, used_ids = [], set(excluded_ids)
    base = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/"
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {label: pool.submit(ZipFile, RemoteZip(base + name)) for label, name in ARCHIVES.items()}
    for label, archive_name in ARCHIVES.items():
        count = 0
        with pending[label].result() as archive:
            names = sorted(archive.namelist(), key=lambda name: digest(f"{seed}:{label}:{name}".encode()))
            for name in names:
                match = MEMBERS[label].fullmatch(name)
                if not match:
                    continue
                ids = set(match.groups())
                if ids & used_ids or len(ids) != len(match.groups()):
                    continue
                original = archive.read(name)
                with Image.open(BytesIO(original)) as image:
                    dimensions = list(image.size)
                    photo = ImageOps.exif_transpose(image).convert("RGB")
                    photo.thumbnail((384, 384), Image.Resampling.LANCZOS)
                    encoded = BytesIO()
                    photo.save(encoded, format="JPEG", quality=85, optimize=True)
                payload = encoded.getvalue()
                hashes = {digest(original), digest(payload)}
                phash = int(compute_phash(BytesIO(payload)), 16)
                if hashes & prior_hashes or any((phash ^ other).bit_count() <= 6 for other in fingerprints):
                    continue
                count += 1
                file = f"X{count:02d}-{label}.jpg"
                (directory / file).write_bytes(payload)
                entries.append({"file": file, "truth": label, "archive": archive_name, "archive_member": name,
                                "source_ids": list(match.groups()), "source_dimensions": dimensions,
                                "scored_dimensions": list(photo.size), "source_sha256": digest(original),
                                "sha256": digest(payload), "phash": f"{phash:016x}"})
                used_ids.update(ids)
                prior_hashes.update(hashes)
                fingerprints.append(phash)
                if count == 6:
                    break
        if count != 6:
            raise RuntimeError(f"Could not select six {label} images.")
    assert sum((directory / row["file"]).stat().st_size for row in entries) <= MAX_IMAGE_BYTES
    manifest = {"dataset": DATASET, "revision": REVISION, "generator": "SimSwap", "source_corpus": "CelebA-HQ",
                "postprocessing": "Publisher GPEN restoration in both classes, then longest side at most 384 pixels and JPEG quality 85 for Kaggle transfer",
                "license": "CC BY-NC 4.0 per Swappir dataset card", "images": len(entries), "seed": seed,
                "selection": "Six per class in seeded hash order; disjoint source IDs; SHA-256 and pHash distance > 6 against accepted images and supplied prior candidates",
                "entries": entries}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Froze {len(entries)} images. Manifest SHA-256 {digest(manifest_path.read_bytes())}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--prior", type=Path, action="append", default=[])
    parser.add_argument("--seed", default=SEED)
    parser.add_argument("--exclude-sources-from", type=Path, help="Earlier Swappir manifest with source IDs to exclude.")
    arguments = parser.parse_args()
    excluded = ()
    if arguments.exclude_sources_from:
        earlier = json.loads(arguments.exclude_sources_from.read_text(encoding="utf-8"))
        if earlier["dataset"] != DATASET:
            parser.error("Source ID exclusions require a Swappir manifest.")
        excluded = {source for row in earlier["entries"] for source in row["source_ids"]}
    select(arguments.directory, arguments.prior, seed=arguments.seed, excluded_ids=excluded)
