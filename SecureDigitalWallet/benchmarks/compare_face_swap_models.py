"""Compare the original wallet model and DeepGuard on the same labeled photos."""
import argparse
import hashlib
import io
import json
import statistics
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

import cv2
import numpy as np
import torch
from PIL import Image, UnidentifiedImageError
from transformers import AutoModelForImageClassification

from benchmarks import benchmark_face_swaps as baseline
from forensic_engine import face_swap


OPENRL = "OpenRL/DeepFakeFace"
OPENRL_REVISION = "eb2a54fbf2567790bd3dc61d09fdaade6bb6c31c"
DEFAULT_MANIFEST = Path(__file__).with_name("openrl_face_swap_extended_selection.json")


class RemoteZip(io.RawIOBase):
    """Read the ZIP directory and selected entries through HTTP range requests."""

    def __init__(self, url):
        self.url = url
        self.position = 0
        with urlopen(Request(url, headers={"Range": "bytes=0-0"}), timeout=30) as response:
            if response.status != 206:
                raise RuntimeError("Dataset host must support ZIP range requests.")
            self.size = int(response.headers["Content-Range"].split("/")[-1])

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = (0, self.position, self.size)[whence] + offset
        return self.position

    def read(self, length=-1):
        stop = self.size if length < 0 else min(self.position + length, self.size)
        if stop <= self.position:
            return b""
        request = Request(
            f"{self.url}?zip_range={self.position}-{stop}",
            headers={"Range": f"bytes={self.position}-{stop - 1}"},
        )
        with urlopen(request, timeout=60) as response:
            expected = f"bytes {self.position}-{stop - 1}/{self.size}"
            if response.status != 206 or response.headers.get("Content-Range") != expected:
                raise RuntimeError("Dataset host returned a different range.")
            data = response.read()
        if len(data) != stop - self.position:
            raise RuntimeError("Truncated ZIP data.")
        self.position = stop
        return data


def samples(cache, manifest_path):
    first = cache / "face_swap_samples" / baseline.DATASET_REVISION
    first.mkdir(parents=True, exist_ok=True)
    for pair in baseline.SAMPLE_IDS:
        for folder in ("real", "fake"):
            file = f"{folder}_{pair:05d}.jpg"
            path = first / file
            if not path.exists():
                url = (f"https://huggingface.co/datasets/{baseline.DATASET}/resolve/"
                       f"{baseline.DATASET_REVISION}/{folder}/{file}")
                with urlopen(url, timeout=45) as response:
                    path.write_bytes(response.read())
            yield "original", file, folder == "fake", path.read_bytes()

    second = cache / "independent_face_swaps"
    second.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for archive in ("wiki.zip", "insight.zip"):
        members = [entry for entry in manifest if entry["archive"] == archive]
        if any(not (second / entry["file"]).is_file() for entry in members):
            url = f"https://huggingface.co/datasets/{OPENRL}/resolve/{OPENRL_REVISION}/{archive}"
            with ZipFile(RemoteZip(url)) as source:
                for entry in members:
                    path = second / entry["file"]
                    if not path.is_file():
                        path.write_bytes(source.read(entry["member"]))
        for entry in members:
            payload = (second / entry["file"]).read_bytes()
            if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                raise ValueError(f"Dataset checksum mismatch for {entry['file']}")
            yield "independent", entry["file"], entry["is_swap"], payload


def prediction(score, is_swap, threshold):
    if score is None:
        return "abstained_swap" if is_swap else "abstained_genuine"
    return baseline.OUTCOMES[is_swap, score >= threshold][0]


def summarize_performance(rows, verdict_key, disagreement_key=None):
    """Report alert accuracy and how often the views produce a decisive result."""
    def percent(count, total):
        return round(100 * count / total, 2) if total else None

    correct = {"TP", "TN"}
    scored = [row for row in rows if row[verdict_key] in {"TP", "TN", "FP", "FN"}]
    decisive = [row for row in scored if disagreement_key is None or not row[disagreement_key]]
    swaps = sum(row["truth"] == "face swap" for row in rows)
    genuine = len(rows) - swaps
    return {
        "images": len(rows),
        "correct_binary_alerts": sum(row[verdict_key] in correct for row in rows),
        "binary_alert_accuracy_percent": percent(sum(row[verdict_key] in correct for row in rows), len(rows)),
        "swap_recall_percent": percent(sum(row[verdict_key] == "TP" for row in rows), swaps),
        "genuine_false_alarm_percent": percent(sum(row[verdict_key] == "FP" for row in rows), genuine),
        "view_disagreement_count": len(scored) - len(decisive),
        "unsupported_count": len(rows) - len(scored),
        "decisive_count": len(decisive),
        "decisive_coverage_percent": percent(len(decisive), len(rows)),
        "correct_decisive_count": sum(row[verdict_key] in correct for row in decisive),
    }


def benchmark(args):
    device = args.device
    gpu = device == "cuda"
    torch.set_num_threads(3)
    if gpu and not torch.cuda.is_available():
        raise SystemExit("This evaluation requires an NVIDIA CUDA runtime.")
    info = {
        "device": device, "torch": str(torch.__version__), "opencv": cv2.__version__,
        "threshold_percent": 50.0, "rows": [],
        "baseline": {"model": baseline.MODEL, "revision": baseline.MODEL_REVISION},
        "replacement": {"model": face_swap.MODEL_NAME, "revision": face_swap.MODEL_REVISION,
                        "weights_sha256": face_swap.MODEL_SHA256},
        "datasets": {"original": [baseline.DATASET, baseline.DATASET_REVISION],
                     "independent": [OPENRL, OPENRL_REVISION]},
    }
    if gpu:
        info["nvidia_smi"] = subprocess.check_output(["nvidia-smi"], text=True)
        info["gpu"] = torch.cuda.get_device_name(0)
        info["cuda"] = torch.version.cuda
        info["grid"], info["block"] = face_swap.GRID, face_swap.BLOCK
        print(info["nvidia_smi"], flush=True)
    old_model = AutoModelForImageClassification.from_pretrained(
        args.baseline_dir or baseline.MODEL, revision=baseline.MODEL_REVISION, use_safetensors=True
    ).eval().to(device)
    new_model = face_swap.FaceSwapDetector(args.model_cache, device)
    cpu_reference = face_swap.FaceSwapDetector(args.model_cache) if gpu else None
    warmup = np.zeros((2, face_swap.SIZE, face_swap.SIZE, 3), dtype=np.uint8)
    new_model.score(warmup)
    if gpu:
        cpu_reference.score(warmup)
    for dataset, name, is_swap, payload in samples(args.data, args.manifest):
        with Image.open(io.BytesIO(payload)) as image:
            pixels = np.asarray(image.convert("RGB").resize((224, 224), Image.Resampling.BILINEAR))
        chw = (pixels.astype(np.float32).transpose(2, 0, 1) / np.float32(255) - np.float32(.5)) / np.float32(.5)
        with torch.inference_mode():
            old_score = round(100 * old_model(pixel_values=torch.from_numpy(chw[None]).to(device))
                              .logits.softmax(-1)[0, 1].item(), 2)
        try:
            crop = new_model.prepare(payload)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
            crop = None
        new_score = None
        view_scores = None
        if crop is not None:
            runs = [new_model.score(crop) for _ in range(3)] if gpu else [new_model.score(crop)]
            view_scores = [round(100 * statistics.median(metrics["view_scores"][view] for _, metrics in runs), 2)
                           for view in (0, 1)]
            new_score = min(view_scores)
            if gpu:
                cpu_runs = [cpu_reference.score(crop) for _ in range(3)]
                info.setdefault("paired_cuda_timings", []).append({
                    "dataset": dataset, "file": name,
                    "cpu": {key: statistics.median(run[1][key] for run in cpu_runs)
                            for key in cpu_runs[0][1] if key.endswith("_ms")},
                    "gpu": {key: statistics.median(run[1][key] for run in runs)
                            for key in runs[0][1] if key.endswith("_ms")},
                    "score_delta_percentage_points": abs(cpu_runs[0][0] - runs[0][0]) * 100,
                })
                if "pixel_check" not in info:
                    info["pixel_check"] = new_model.score(crop, verify_pixels=True)[1]["pixel_check"]
        old_verdict = prediction(old_score, is_swap, info["threshold_percent"])
        new_verdict = prediction(new_score, is_swap, info["threshold_percent"])
        row = {"dataset": dataset, "file": name, "sha256": hashlib.sha256(payload).hexdigest(),
               "truth": "face swap" if is_swap else "genuine",
               "old_score": old_score, "new_score": new_score, "new_view_scores": view_scores,
               "view_disagreement": view_scores is not None and new_score < info["threshold_percent"] <= max(view_scores),
               "old_verdict": old_verdict, "new_verdict": new_verdict}
        info["rows"].append(row)
        print(f"{dataset:11} {name:14} {row['truth']:9} {old_score:6.2f}% {old_verdict:2} -> {new_score} {new_verdict}", flush=True)
    info["summary"] = {
        dataset: {key: {verdict: sum(row[key] == verdict and row["dataset"] == dataset for row in info["rows"])
                        for verdict in ("TP", "TN", "FP", "FN", "abstained_swap", "abstained_genuine")}
                  for key in ("old_verdict", "new_verdict")}
        for dataset in info["datasets"]
    }
    info["performance"] = {}
    for dataset in info["datasets"]:
        group = [row for row in info["rows"] if row["dataset"] == dataset]
        info["performance"][dataset] = {
            "baseline": summarize_performance(group, "old_verdict"),
            "deepguard": summarize_performance(group, "new_verdict", "view_disagreement"),
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(info["summary"], indent=2), flush=True)
    print(json.dumps(info["performance"], indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--data", type=Path, default=Path("artifacts"))
    parser.add_argument("--model-cache", type=Path, default=Path("artifacts/dfds_weights"))
    parser.add_argument("--baseline-dir", type=Path)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=Path("artifacts/face_swap_comparison.json"))
    benchmark(parser.parse_args())


if __name__ == "__main__":
    main()
