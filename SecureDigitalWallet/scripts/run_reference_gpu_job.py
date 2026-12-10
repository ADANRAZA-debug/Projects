"""Process a wallet reference job on NVIDIA CUDA and return digest-bound scores."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
from PIL import Image

from forensic_engine.detector_spec import REFERENCE_CUTOFF, REFERENCE_MODEL, REFERENCE_REVISION
from forensic_engine.reference_face import BLOCK, GRID, CudaReference, align_face, cosine, load_models, read_rgb


def checked_image(archive, member, expected):
    payload = archive.read(member)
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {member}")
    return payload


def run(job, output, cache):
    with ZipFile(job) as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
        if (manifest.get("model_name"), manifest.get("model_revision"), manifest.get("cosine_threshold")) != (
            REFERENCE_MODEL, REFERENCE_REVISION, REFERENCE_CUTOFF,
        ):
            raise ValueError("Export a fresh SFace reference job.")
        reference = checked_image(archive, "gpu_job/reference/original", manifest["reference_sha256"])
        model, detector, recognizer = load_models(cache)
        gpu = CudaReference(model)
        print(subprocess.check_output(["nvidia-smi"], text=True), flush=True)
        ref_crop = align_face(read_rgb(reference), detector, recognizer)
        if ref_crop is None:
            raise ValueError("The trusted original has no supported face.")
        original, pixels = gpu.vector(ref_crop, verify=True)
        if pixels["pixel_mismatches"]:
            raise RuntimeError("CPU and CUDA pixel layouts disagree.")
        results = []
        for entry in manifest["candidates"]:
            name = PurePosixPath(entry["filename"])
            if name.name != str(name) or str(name) in {".", ".."} or "\\" in str(name):
                raise ValueError("Invalid candidate filename.")
            data = checked_image(archive, f"gpu_job/images/{name}", entry["sha256"])
            score = None
            try:
                crop = align_face(read_rgb(data), detector, recognizer)
            except (OSError, ValueError, Image.DecompressionBombError, cv2.error):
                status = "unreadable"
            else:
                status = "no_supported_face"
                if crop is not None:
                    score = cosine(original, gpu.vector(crop)[0], recognizer)
                    status = "scored"
            results.append({"candidate_id": entry["candidate_id"], "sha256": entry["sha256"],
                            "model_name": REFERENCE_MODEL, "cosine": score, "status": status})
            print(name, status, score, flush=True)
    report = {"job_id": manifest["job_id"], "reference_sha256": manifest["reference_sha256"],
              "model_revision": REFERENCE_REVISION, "cosine_threshold": REFERENCE_CUTOFF,
              "gpu_device": gpu.torch.cuda.get_device_name(0), "results": results,
              "cuda": {"grid": GRID, "block": BLOCK, "pixel_check": pixels,
                       "operations": gpu.verify_profile()}}
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("gpu_results/results.json", json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reference_gpu_results.zip"))
    parser.add_argument("--cache", type=Path, default=Path("artifacts/grace_cache"))
    args = parser.parse_args()
    run(args.job, args.output, args.cache)
