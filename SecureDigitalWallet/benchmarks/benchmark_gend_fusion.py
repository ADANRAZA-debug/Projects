"""Run the pinned reference-free upgrade against the old policy on both cohorts."""

import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

import torch

from benchmarks.benchmark_standalone_detectors import fetch_images
from forensic_engine import gend_face, gend_pe


def decision(score, truth, cutoff):
    if score is None:
        return "unsupported_" + truth
    if truth == "swap":
        return "caught_swap" if score >= cutoff else "missed_swap"
    return "false_alarm" if score >= cutoff else "correct_real"


def main():
    if not torch.cuda.is_available() or "T4" not in torch.cuda.get_device_name(0).split():
        raise RuntimeError("Select a Tesla T4 runtime.")
    torch.set_num_threads(3)
    base = Path("benchmarks")
    selection_bytes = (base / "gend_fusion_selection.json").read_bytes()
    selection = json.loads(selection_bytes)
    cache = Path("gend_fusion_cache")
    photos = fetch_images(selection, cache / "photos")
    if len({hashlib.sha256(x).hexdigest() for x in photos.values()}) != len(selection["entries"]):
        raise ValueError("Duplicate bytes in benchmark.")
    detector = gend_pe.GenDFusionDetector(cache)
    rows = []
    for entry in selection["entries"]:
        data = photos[entry["id"]]
        digest = hashlib.sha256(data).hexdigest()
        if entry.get("expected_sha256", digest) != digest:
            raise ValueError(f"Replay SHA-256 mismatch for {entry['id']}.")
        scores = detector.score_pair(data)
        before, after = scores["before_score"], scores["after_score"]
        rows.append({**entry, "sha256": digest, **scores,
                     "before": decision(before, entry["truth"], 59),
                     "after": decision(after, entry["truth"], gend_pe.CUTOFF)})
        print(entry["id"], rows[-1]["before"], rows[-1]["after"], before, after, flush=True)
    counts = {cohort: {mode: dict(Counter(row[mode] for row in rows if row["cohort"] == cohort))
                       for mode in ("before", "after")} for cohort in ("same_48", "fresh_48")}
    proof = {"gpu": torch.cuda.get_device_name(0), "cuda": torch.version.cuda, "references_supplied": 0,
             "nvidia_smi": subprocess.check_output(["nvidia-smi"], text=True),
             "clip_device": str(next(detector.clip.encoder.parameters()).device),
             "pe_device": str(next(detector.pe.parameters()).device),
             "clip_checkpoint": [gend_face.MODEL, gend_face.REVISION, gend_face.WEIGHTS_SHA256],
             "pe_checkpoint": [gend_pe.MODEL, gend_pe.REVISION, gend_pe.WEIGHTS_SHA256],
             "fusion_weights": gend_pe.FUSION_WEIGHTS, "before_cutoff": 59, "after_cutoff": gend_pe.CUTOFF,
             "selection_sha256": hashlib.sha256(selection_bytes).hexdigest(), "counts": counts, "rows": rows}
    Path("gend_fusion_cuda.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(counts), flush=True)


if __name__ == "__main__":
    main()
