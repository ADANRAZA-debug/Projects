"""Score a frozen, paired still-photo holdout with the wallet's reference-free CUDA worker."""

import argparse
import hashlib
import json
import subprocess
import time
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from benchmarks.benchmark_standalone_detectors import fetch_images
from forensic_engine.detector_spec import GEND_MODEL, GEND_MULTIVIEW_CUTOFF, GEND_MULTIVIEW_POLICY, GEND_REVISION
from scripts.run_gend_gpu_job import run


def evaluate(selection_path, folder):
    folder.mkdir(parents=True, exist_ok=True)
    raw_selection = selection_path.read_bytes()
    selection = json.loads(raw_selection)
    entries = selection["entries"]
    images = fetch_images(selection, folder / "photos")
    if len({hashlib.sha256(data).hexdigest() for data in images.values()}) != len(entries):
        raise ValueError("Holdout inputs must be distinct.")
    job, results = folder / "gend_job.zip", folder / "gend_results.zip"
    manifest = {"job_id": "gend-holdout-" + hashlib.sha256(raw_selection).hexdigest()[:16],
                "model_name": GEND_MODEL, "model_revision": GEND_REVISION,
                "threshold": GEND_MULTIVIEW_CUTOFF, "gend_policy": GEND_MULTIVIEW_POLICY, "candidates": []}
    with ZipFile(job, "w", ZIP_DEFLATED) as archive:
        for entry in entries:
            candidate_id = entry["id"]
            data = images[candidate_id]
            filename = f"{candidate_id}.jpg"
            archive.writestr("gpu_job/images/" + filename, data)
            manifest["candidates"].append({"candidate_id": candidate_id, "filename": filename,
                                            "sha256": hashlib.sha256(data).hexdigest()})
        archive.writestr("gpu_job/manifest.json", json.dumps(manifest))
    device = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], text=True)
    if not any("T4" in name.split() for name in device.splitlines()):
        raise RuntimeError("This benchmark requires an NVIDIA T4.")
    started = time.perf_counter()
    run(job, results, folder / "model")
    elapsed = time.perf_counter() - started
    with ZipFile(results) as archive:
        worker = json.loads(archive.read("gpu_results/results.json"))
    by_id = {row["candidate_id"]: row for row in worker["results"]}
    if set(by_id) != set(images):
        raise ValueError("Worker did not score the complete holdout.")
    rows = []
    for entry in entries:
        row = by_id[entry["id"]]
        score = row["deepfake_score"]
        flagged = score is not None and score >= worker["threshold"]
        if score is None:
            outcome = "unsupported_swap" if entry["truth"] == "swap" else "unsupported_real"
        elif entry["truth"] == "swap":
            outcome = "caught_swap" if flagged else "missed_swap"
        else:
            outcome = "false_alarm" if flagged else "correct_real"
        rows.append({**entry, **row, "outcome": outcome})
    counts = Counter(row["outcome"] for row in rows)
    proof = {"dataset": selection["dataset"], "revision": selection["revision"],
             "selection_sha256": hashlib.sha256(raw_selection).hexdigest(),
             "result_zip_sha256": hashlib.sha256(results.read_bytes()).hexdigest(),
             "references_supplied": 0, "gpu": worker["gpu_device"], "cuda": worker["cuda"],
             "model": GEND_MODEL, "model_revision": worker["model_revision"],
             "policy": worker["gend_policy"], "threshold": worker["threshold"],
             "nvidia_smi": subprocess.check_output(["nvidia-smi"], text=True),
             "worker_seconds_including_model_setup": elapsed, "total_inputs": len(rows),
             "accuracy_including_unsupported": (counts["caught_swap"] + counts["correct_real"]) / len(rows),
             "counts": {key: counts[key] for key in ("caught_swap", "missed_swap", "correct_real",
                                                    "false_alarm", "unsupported_swap", "unsupported_real")},
             "rows": rows}
    output = folder / "gend_holdout_cuda.json"
    output.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof["counts"]) + f" | {proof['accuracy_including_unsupported']:.1%} accuracy")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=Path("benchmarks/gend_holdout_selection.json"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/gend-holdout"))
    args = parser.parse_args()
    evaluate(args.selection, args.output)
