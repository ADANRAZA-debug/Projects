"""Replay pinned images on CUDA using the original and multi-view GenD policies."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import torch

from benchmarks.benchmark_standalone_detectors import fetch_images
from forensic_engine.detector_spec import GEND_CUTOFF, GEND_MULTIVIEW_CUTOFF, GEND_MULTIVIEW_POLICY
from forensic_engine.gend_face import GenDFaceDetector, MULTIVIEW_CONTEXTS, WEIGHTS_SHA256


SELECTION = Path(__file__).with_name("gend_multiview_selection.json")


def compare(cache):
    if not torch.cuda.is_available():
        raise RuntimeError("Select an NVIDIA CUDA runtime.")
    torch.set_num_threads(3)
    selection = json.loads(SELECTION.read_bytes())
    photos = fetch_images(selection, cache / "photos")
    detector = GenDFaceDetector(cache)
    rows = []
    for entry in selection["entries"]:
        payload = photos[entry["id"]]
        digest = hashlib.sha256(payload).hexdigest()
        if entry.get("expected_sha256", digest) != digest:
            raise ValueError(f"Input SHA-256 differs for {entry['id']}")
        crops = detector.prepare_views(payload, MULTIVIEW_CONTEXTS)
        if crops is None:
            before, after, scores, baseline_ms, multiview_ms = None, None, None, None, None
        else:
            before, baseline_ms = detector.score(crops[0])
            after, multiview_ms, scores = detector.score_multiview(crops)
        rows.append({**entry, "sha256": digest, "before_score": before, "after_score": after,
                     "view_scores": scores, "before_cuda_ms": baseline_ms, "after_cuda_ms": multiview_ms,
                     "before": verdict(before, GEND_CUTOFF), "after": verdict(after, GEND_MULTIVIEW_CUTOFF)})
        print(entry["cohort"], entry["pair"], entry["truth"], before, after, rows[-1]["after"], flush=True)
    return {"gpu": torch.cuda.get_device_name(0), "torch_cuda": torch.version.cuda,
            "model_device": str(next(detector.encoder.parameters()).device),
            "nvidia_smi": subprocess.check_output(["nvidia-smi"], text=True), "references_supplied": 0,
            "policy": GEND_MULTIVIEW_POLICY, "contexts": MULTIVIEW_CONTEXTS,
            "before_cutoff": GEND_CUTOFF, "after_cutoff": GEND_MULTIVIEW_CUTOFF,
            "weights_sha256": WEIGHTS_SHA256, "selection_sha256": hashlib.sha256(SELECTION.read_bytes()).hexdigest(),
            "rows": rows}


def verdict(score, cutoff):
    return "uncertain" if score is None else "flagged" if score >= cutoff else "unflagged"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("gend_multiview_cuda.json"))
    parser.add_argument("--cache", type=Path, default=Path("standalone_comparison_cache"))
    args = parser.parse_args()
    args.output.write_text(json.dumps(compare(args.cache), indent=2) + "\n", encoding="utf-8")
