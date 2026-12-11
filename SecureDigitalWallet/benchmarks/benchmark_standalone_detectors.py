"""Score the same pinned, single-image inputs on three CUDA face-swap detectors."""
import hashlib
import io
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps, UnidentifiedImageError

from benchmarks import benchmark_grace as grace
from benchmarks.compare_face_swap_models import RemoteZip
from forensic_engine import face_swap, gend_face
from scripts.run_face_swap_gpu_job import run as run_deepguard


SELECTION = Path(__file__).with_name("standalone_improvement_selection.json")
OUTPUT = Path("standalone_improved_cuda.json")


def fetch_images(selection, cache):
    url = f"https://huggingface.co/datasets/{selection['dataset']}/resolve/{selection['revision']}"
    cache.mkdir(parents=True, exist_ok=True)

    def load_archive(name):
        sources = [entry for entry in selection["entries"] if entry["archive"] == name]
        if any(not (cache / item["id"]).is_file() for item in sources):
            with ZipFile(RemoteZip(f"{url}/{name}.zip")) as archive:
                for item in sources:
                    destination = cache / item["id"]
                    if not destination.exists():
                        destination.write_bytes(archive.read(item["member"]))
        return {item["id"]: (cache / item["id"]).read_bytes() for item in sources}

    with ThreadPoolExecutor(max_workers=2) as pool:
        real, swapped = pool.map(load_archive, ("wiki", "insight"))
    return real | swapped


def deepguard_scores(cache, images):
    with TemporaryDirectory() as folder:
        job, output = Path(folder) / "job.zip", Path(folder) / "results.zip"
        manifest = {"job_id": "standalone-comparison", "model_name": face_swap.MODEL_NAME,
                    "model_revision": face_swap.MODEL_REVISION, "candidates": []}
        with ZipFile(job, "w") as archive:
            for identifier, payload in sorted(images.items()):
                name = identifier + ".jpg"
                archive.writestr(f"gpu_job/images/{name}", payload)
                manifest["candidates"].append({"candidate_id": identifier, "filename": name,
                                               "sha256": hashlib.sha256(payload).hexdigest()})
            archive.writestr("gpu_job/manifest.json", json.dumps(manifest))
        run_deepguard(job, output, cache, 50.0)
        with ZipFile(output) as archive:
            return json.loads(archive.read("gpu_results/results.json"))


def compare(cache):
    assert torch.cuda.is_available(), "Use an NVIDIA CUDA runtime."
    torch.set_num_threads(3)
    selection = json.loads(SELECTION.read_bytes())
    inputs = fetch_images(selection, cache / "photos")
    rows = []
    for entry in selection["entries"]:
        sha256 = hashlib.sha256(inputs[entry["id"]]).hexdigest()
        if entry.get("expected_sha256", sha256) != sha256:
            raise ValueError(f"Prior test image digest changed for {entry['id']}")
        rows.append({**entry, "sha256": sha256})
    if len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("Duplicated input bytes in the test set.")

    deepguard = deepguard_scores(cache, inputs)
    deepguard_by_id = {item["candidate_id"]: item for item in deepguard["results"]}
    grace_url = f"https://huggingface.co/{grace.MODEL}/resolve/{grace.REVISION}/v2_full_ffpp/grace_student.onnx"
    grace_model = face_swap.verified_file(cache / "grace_student.onnx", grace_url, grace.ONNX_SHA256)
    yunet = cv2.FaceDetectorYN.create(str(cache / "yunet.onnx"), "", (320, 320), .75, .3, 5000)
    grace_cuda = grace.CudaScorer(grace_model)
    gend = gend_face.GenDFaceDetector(cache)
    if not next(gend.encoder.parameters()).is_cuda or not next(gend.head.parameters()).is_cuda:
        raise RuntimeError("GenD model did not load on CUDA.")
    for row in rows:
        payload = inputs[row["id"]]
        old = deepguard_by_id[row["id"]]
        views = old.get("view_scores")
        row["deepguard"] = {"score": old["deepfake_score"], "views": views,
                            "verdict": "uncertain" if views and min(views) < 50 <= max(views)
                            else verdict(old["deepfake_score"], 50), "cuda_ms": old.get("gpu_ms")}
        with Image.open(io.BytesIO(payload)) as image:
            pixels = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
        crop = grace.crop_face(pixels, yunet)
        if crop is None:
            score, timings = None, None
        else:
            logit, timings, _ = grace_cuda.run(crop)
            score = grace.score_percent(logit)
        row["grace"] = {"score": score, "verdict": verdict(score, grace.THRESHOLD), "cuda_ms": timings}
        try:
            crop = gend.prepare(payload)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
            crop = None
        score, inference_ms = (None, None) if crop is None else gend.score(crop)
        row["gend"] = {"score": score, "verdict": verdict(score, gend_face.CUTOFF), "cuda_inference_ms": inference_ms}
        print(row["cohort"], row["pair"], row["truth"], *(row[k]["verdict"] for k in ("deepguard", "grace", "gend")), flush=True)

    profile = Path(grace_cuda.session.end_profiling())
    ops = sorted({e["args"]["op_name"] for e in json.loads(profile.read_bytes()) if e.get("cat") == "Node"
                  and e.get("args", {}).get("provider") == "CUDAExecutionProvider" and "op_name" in e["args"]})
    profile.unlink()
    if not any("Conv" in operation for operation in ops):
        raise RuntimeError("No GRACE convolution ran on CUDA.")
    return {"gpu": torch.cuda.get_device_name(0), "torch_cuda": torch.version.cuda,
            "nvidia_smi": subprocess.check_output(["nvidia-smi"], text=True), "references_supplied": 0,
            "selection_sha256": hashlib.sha256(SELECTION.read_bytes()).hexdigest(),
            "checkpoints": {"deepguard": [face_swap.MODEL_REVISION, face_swap.MODEL_SHA256],
                            "grace": [grace.REVISION, grace.ONNX_SHA256],
                            "gend": [gend_face.REVISION, gend_face.WEIGHTS_SHA256]},
            "thresholds": {"deepguard": 50.0, "grace": grace.THRESHOLD, "gend": gend_face.CUTOFF},
            "grace_profiled_cuda_ops": ops, "gend_torch_device": str(next(gend.encoder.parameters()).device),
            "rows": rows}


def verdict(score, cutoff):
    return "uncertain" if score is None else "flagged" if score >= cutoff else "unflagged"


if __name__ == "__main__":
    report = compare(Path("standalone_comparison_cache"))
    OUTPUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for cohort in ("same_24", "fresh_24"):
        for detector in ("deepguard", "grace", "gend"):
            outcomes = Counter((r["truth"], r[detector]["verdict"]) for r in report["rows"] if r["cohort"] == cohort)
            print(cohort, detector, dict(outcomes), flush=True)
