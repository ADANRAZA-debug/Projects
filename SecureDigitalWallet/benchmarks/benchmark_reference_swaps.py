"""Evaluate face consistency when the wallet has a trusted original of the candidate."""
import argparse
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from backend.fingerprint import compute_phash, phash_similarity
from benchmarks.benchmark_grace import ROOT, load_image
from forensic_engine.face_swap import YUNET_REVISION, YUNET_SHA256, verified_file


SFACE_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
SFACE_REVISION = "ba91a3b91d00d76e86540d4013f944bd6b514e39"
COSINE_THRESHOLD = 0.363
CALIBRATED_THRESHOLD = 0.50


def embedding(pixels, detector, recognizer):
    height, width = pixels.shape[:2]
    scale = min(1, 640 / max(width, height))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    reduced = cv2.resize(pixels, size) if scale < 1 else pixels
    detector.setInputSize(size)
    _, faces = detector.detect(cv2.cvtColor(reduced, cv2.COLOR_RGB2BGR))
    if faces is None:
        return None
    face = max(faces, key=lambda region: region[2] * region[3]).copy()
    face[:14] /= scale
    aligned = recognizer.alignCrop(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR), face)
    return recognizer.feature(aligned).copy()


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


def benchmark(cache, output, manifest):
    zoo = "https://media.githubusercontent.com/media/opencv/opencv_zoo"
    sface = verified_file(cache / "sface.onnx", f"{zoo}/{SFACE_REVISION}/models/face_recognition_sface/"
                         "face_recognition_sface_2021dec.onnx", SFACE_SHA256)
    yunet = verified_file(cache / "yunet.onnx", f"{zoo}/{YUNET_REVISION}/models/face_detection_yunet/"
                         "face_detection_yunet_2023mar.onnx", YUNET_SHA256)
    detector = cv2.FaceDetectorYN.create(str(yunet), "", (320, 320), .75, .3, 5000)
    recognizer = cv2.FaceRecognizerSF.create(str(sface), "")
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    pairs = {}
    for entry in entries:
        pairs.setdefault((entry["dataset"], entry["pair"]), {})[entry["is_swap"]] = entry

    rows = []
    for (dataset, pair), reference_entries in pairs.items():
        reference_entry, swapped_entry = reference_entries[False], reference_entries[True]
        original = load_image(reference_entry, cache)
        swapped = load_image(swapped_entry, cache)
        face = embedding(original, detector, recognizer)
        original_hash = fingerprint(original)
        candidates = {
            "swap": swapped,
            "ordinary_edit": edited_original(original, .02, 480, 62),
            "heavy_edit": edited_original(original, .08, 256, 35),
        }
        for kind, pixels in candidates.items():
            similarity = float(phash_similarity(original_hash, fingerprint(pixels)))
            other = embedding(pixels, detector, recognizer)
            score = (float(recognizer.match(face, other, cv2.FaceRecognizerSF_FR_COSINE))
                     if face is not None and other is not None else None)
            decision = "unsupported" if score is None else "review" if score < COSINE_THRESHOLD else "pass"
            rows.append({
                "dataset": dataset, "pair": pair, "generator": swapped_entry["generator"],
                "kind": kind, "phash_similarity": similarity, "search_qualified": similarity >= 60,
                "reference_rgb_sha256": reference_entry["rgb_sha256"],
                "candidate_rgb_sha256": hashlib.sha256(pixels.tobytes()).hexdigest(),
                "cosine": score, "decision": decision,
            })
            print(dataset, pair, kind, similarity, score, decision, flush=True)
    summary = summarize(rows, COSINE_THRESHOLD)
    report = {"model": "OpenCV SFace", "model_revision": SFACE_REVISION, "weights_sha256": SFACE_SHA256,
              "device": "CPU", "cosine_review_threshold": COSINE_THRESHOLD,
              "phash_search_threshold_percent": 60, "summary": summary,
              "calibrated_cosine_threshold": CALIBRATED_THRESHOLD,
              "calibrated_summary": summarize(rows, CALIBRATED_THRESHOLD), "rows": rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"published_cutoff": summary, "calibrated_cutoff": report["calibrated_summary"]}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("artifacts/grace_cache"))
    parser.add_argument("--output", type=Path, default=Path("benchmarks/reference_face_swap_cpu.json"))
    parser.add_argument("--manifest", type=Path, default=ROOT / "grace_fresh_selection.json")
    args = parser.parse_args()
    benchmark(args.cache, args.output, args.manifest)


if __name__ == "__main__":
    main()
