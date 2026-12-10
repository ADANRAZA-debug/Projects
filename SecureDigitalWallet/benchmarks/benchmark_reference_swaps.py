"""Evaluate face consistency when the wallet has a trusted original of the candidate."""
import argparse
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

from backend.fingerprint import compute_phash, phash_similarity
from benchmarks.benchmark_grace import ROOT, load_image
from forensic_engine.detector_spec import REFERENCE_CUTOFF, REFERENCE_REVISION
from forensic_engine.reference_face import CudaReference, WEIGHTS_SHA256, align_face, cosine, load_models


COSINE_THRESHOLD = 0.363
CALIBRATED_THRESHOLD = REFERENCE_CUTOFF


def edited_original(pixels, crop_fraction, resolution, jpeg_quality):
    image = Image.fromarray(pixels)
    width, height = image.size
    x, y = max(1, round(width * crop_fraction)), max(1, round(height * crop_fraction))
    image = image.crop((x, y, width - x, height - y))
    image.thumbnail((resolution, resolution), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=jpeg_quality)
    buffer.seek(0)
    with Image.open(buffer) as compressed:
        return np.asarray(compressed.convert("RGB"))


def fingerprint(pixels):
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    stream.seek(0)
    return compute_phash(stream)


def summarize(rows, cutoff):
    counts = {}
    for row in rows:
        if not row["search_qualified"]:
            decision = "below_search_cutoff"
        elif row["cosine"] is None:
            decision = "unsupported"
        else:
            decision = "review" if row["cosine"] < cutoff else "pass"
        counts.setdefault(row["dataset"], {}).setdefault(row["kind"], Counter())[decision] += 1
    return counts


def benchmark(cache, output, manifest, device="cpu"):
    model, detector, recognizer = load_models(cache)
    gpu = CudaReference(model) if device == "cuda" else None
    gpu_evidence = {}
    if gpu:
        import subprocess
        gpu_evidence["device_name"] = gpu.torch.cuda.get_device_name(0)
        gpu_evidence["nvidia_smi"] = subprocess.check_output(["nvidia-smi"], text=True)
        print(gpu_evidence["nvidia_smi"], flush=True)
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    pairs = {}
    for entry in entries:
        pairs.setdefault((entry["dataset"], entry["pair"]), {})[entry["is_swap"]] = entry

    rows = []
    for (dataset, pair), reference_entries in pairs.items():
        reference_entry, swapped_entry = reference_entries[False], reference_entries[True]
        original = load_image(reference_entry, cache)
        swapped = load_image(swapped_entry, cache)
        original_crop = align_face(original, detector, recognizer)
        face = recognizer.feature(original_crop) if original_crop is not None else None
        gpu_face = gpu.vector(original_crop)[0] if gpu and original_crop is not None else None
        original_hash = fingerprint(original)
        candidates = {
            "swap": swapped,
            "ordinary_edit": edited_original(original, .02, 480, 62),
            "heavy_edit": edited_original(original, .08, 256, 35),
        }
        for kind, pixels in candidates.items():
            similarity = float(phash_similarity(original_hash, fingerprint(pixels)))
            candidate = align_face(pixels, detector, recognizer)
            score, delta = None, None
            if face is not None and candidate is not None:
                score = cosine(face, recognizer.feature(candidate), recognizer)
                if gpu:
                    vector, proof = gpu.vector(candidate, verify="pixel_check" not in gpu_evidence)
                    if proof is not None:
                        if proof["pixel_mismatches"]:
                            raise RuntimeError("CPU and CUDA pixel layout differ.")
                        gpu_evidence["pixel_check"] = proof
                    cuda_score = cosine(gpu_face, vector, recognizer)
                    delta = abs(score - cuda_score)
                    if delta > .0005:
                        raise RuntimeError("CPU and CUDA cosine scores differ by more than 0.0005.")
                    score = cuda_score
            decision = "unsupported" if score is None else "review" if score < COSINE_THRESHOLD else "pass"
            rows.append({
                "dataset": dataset, "pair": pair, "generator": swapped_entry["generator"],
                "kind": kind, "phash_similarity": similarity, "search_qualified": similarity >= 60,
                "reference_rgb_sha256": reference_entry["rgb_sha256"],
                "candidate_rgb_sha256": hashlib.sha256(pixels.tobytes()).hexdigest(),
                "cosine": score, "decision": decision,
                **({"cpu_cuda_cosine_delta": delta} if gpu else {}),
            })
            print(dataset, pair, kind, similarity, score, decision, flush=True)
    summary = summarize(rows, COSINE_THRESHOLD)
    if gpu:
        gpu_evidence["cuda_operations"] = gpu.verify_profile()
    report = {"model": "OpenCV SFace", "model_revision": REFERENCE_REVISION, "weights_sha256": WEIGHTS_SHA256,
              "device": device.upper(), "cosine_review_threshold": COSINE_THRESHOLD,
              "phash_search_threshold_percent": 60, "summary": summary,
              "calibrated_cosine_threshold": CALIBRATED_THRESHOLD, **gpu_evidence,
              "calibrated_summary": summarize(rows, CALIBRATED_THRESHOLD), "rows": rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"published_cutoff": summary, "calibrated_cutoff": report["calibrated_summary"]}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("artifacts/grace_cache"))
    parser.add_argument("--output", type=Path, default=Path("benchmarks/reference_face_swap_cpu.json"))
    parser.add_argument("--manifest", type=Path, default=ROOT / "grace_fresh_selection.json")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    benchmark(args.cache, args.output, args.manifest, args.device)


if __name__ == "__main__":
    main()
