"""Run a digest-bound SecureDigitalWallet face-swap job on an NVIDIA runtime."""
import argparse
import hashlib
import json
import statistics
import subprocess
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np
import torch
from PIL import Image, UnidentifiedImageError

from forensic_engine import face_swap


def run(job, output, model_cache, threshold):
    if not torch.cuda.is_available():
        raise SystemExit("Select an NVIDIA CUDA runtime.")
    device = torch.cuda.get_device_name(0)
    print(subprocess.check_output(["nvidia-smi"], text=True), flush=True)
    print(f"CUDA grid {face_swap.GRID}, block {face_swap.BLOCK}", flush=True)
    with ZipFile(job) as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
        if (manifest.get("model_name"), manifest.get("model_revision")) != (face_swap.MODEL_NAME, face_swap.MODEL_REVISION):
            raise ValueError("Export a face-swap job for the pinned model in this worker.")
        cpu = face_swap.FaceSwapDetector(model_cache)
        gpu = face_swap.FaceSwapDetector(model_cache, "cuda")
        blank = np.zeros((2, face_swap.SIZE, face_swap.SIZE, 3), dtype=np.uint8)
        cpu.score(blank)
        gpu.score(blank)
        results = []
        for item in manifest["candidates"]:
            name = PurePosixPath(item["filename"])
            if name.name != str(name) or str(name) in {".", ".."}:
                raise ValueError("Invalid candidate filename.")
            payload = archive.read(f"gpu_job/images/{name}")
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError(f"Candidate digest mismatch for {name}.")
            row = {key: item[key] for key in ("candidate_id", "sha256")}
            row.update(model_name=face_swap.MODEL_NAME, deepfake_score=None)
            try:
                crop = gpu.prepare(payload)
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
                row["status"] = "unreadable"
            else:
                if crop is None:
                    row["status"] = "no_supported_face"
                else:
                    cpu_runs = [cpu.score(crop) for _ in range(3)]
                    gpu_runs = [gpu.score(crop) for _ in range(3)]
                    row.update(
                        status="scored",
                        view_scores=[round(100 * statistics.median(metrics["view_scores"][view]
                                    for _, metrics in gpu_runs), 2) for view in (0, 1)],
                        cpu_gpu_score_delta=abs(cpu_runs[0][0] - gpu_runs[0][0]) * 100,
                        cpu_ms=median_timings(cpu_runs),
                        gpu_ms=median_timings(gpu_runs),
                    )
                    row["deepfake_score"] = min(row["view_scores"])
            results.append(row)
            print(f"{name}  {row['status']}  {row['deepfake_score']}", flush=True)
    report = {
        "job_id": manifest["job_id"], "gpu_device": device,
        "model_revision": face_swap.MODEL_REVISION, "threshold": threshold,
        "cuda": {"version": torch.version.cuda, "grid": face_swap.GRID, "block": face_swap.BLOCK},
        "benchmark": [{key: row[key] for key in ("candidate_id", "cpu_ms", "gpu_ms", "cpu_gpu_score_delta")}
                      for row in results if row["status"] == "scored"],
        "results": results,
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("gpu_results/results.json", json.dumps(report, indent=2))
    print(f"Saved {output}", flush=True)


def median_timings(runs):
    return {key: round(statistics.median(metrics[key] for _, metrics in runs), 4)
            for key in runs[0][1] if key.endswith("_ms")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--output", type=Path, default=Path("face_swap_gpu_results.zip"))
    parser.add_argument("--model-cache", type=Path, default=Path("artifacts/dfds_weights"))
    parser.add_argument("--threshold", type=float, default=50.0)
    args = parser.parse_args()
    if not 0 <= args.threshold <= 100:
        parser.error("The threshold must be in [0, 100].")
    run(args.job, args.output, args.model_cache, args.threshold)


if __name__ == "__main__":
    main()
