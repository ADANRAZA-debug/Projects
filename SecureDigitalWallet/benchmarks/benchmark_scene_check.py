"""Compare the two wallet policies on the same digest-pinned photo candidates."""
import argparse
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.fingerprint import phash_similarity
from benchmarks.benchmark_reference_swaps import edited_original, fingerprint
from forensic_engine.detector_spec import REFERENCE_CUTOFF, REFERENCE_SCENE_CHECK, REFERENCE_SCENE_CUTOFF
from forensic_engine.face_swap import verified_file
from forensic_engine.reference_face import (
    CudaReference, align_face, cosine, load_models, read_rgb, same_scene, scene_features,
)


def benchmark(selection, cache, device):
    data = json.loads(selection.read_text(encoding="utf-8"))
    url = f"https://huggingface.co/datasets/{data['dataset']}/resolve/{data['revision']}"
    model, detector, recognizer = load_models(cache)
    gpu = CudaReference(model) if device == "cuda" else None
    evidence = {}
    if gpu:
        evidence = {"device_name": gpu.torch.cuda.get_device_name(0),
                    "nvidia_smi": subprocess.check_output(["nvidia-smi"], text=True)}
        print(evidence["nvidia_smi"], flush=True)
    def fetch(item):
        source, expected = item
        directory, name = source.split("/")
        path = verified_file(cache / "scene_photos" / name, f"{url}/{source}", expected)
        return (directory, int(Path(name).stem.split("_")[1])), read_rgb(path.read_bytes())

    with ThreadPoolExecutor(max_workers=8) as pool:
        photos = dict(pool.map(fetch, data["sha256"].items()))

    def embedding(rgb):
        crop = align_face(rgb, detector, recognizer)
        if crop is None:
            return None
        if not gpu:
            return recognizer.feature(crop)
        vector, pixel_check = gpu.vector(crop, verify="pixel_check" not in evidence)
        if pixel_check is not None:
            if pixel_check["pixel_mismatches"]:
                raise RuntimeError("CPU and CUDA pixel layouts differ.")
            evidence["pixel_check"] = pixel_check
        return vector

    cohorts = {}
    for name, pairs in data["cohorts"].items():
        rows = cohorts[name] = []
        for pair, unrelated in pairs:
            original = photos["real", pair]
            signature = scene_features(original)
            reference = embedding(original)
            original_hash = fingerprint(original)
            candidates = {"genuine_edit": edited_original(original, .02, 480, 62),
                          "swap": photos["fake", pair], "unrelated": photos["real", unrelated]}
            for truth, pixels in candidates.items():
                similarity = float(phash_similarity(original_hash, fingerprint(pixels)))
                verified, score = None, None
                before = after = "no_phash_match"
                if similarity >= 60:
                    verified = same_scene(signature, scene_features(pixels))
                    vector = embedding(pixels) if reference is not None else None
                    score = cosine(reference, vector, recognizer) if vector is not None else None
                    before = "no_supported_face" if score is None else "review" if score < REFERENCE_CUTOFF else "consistent"
                    if not verified:
                        after = "scene_unverified"
                    elif score is None:
                        after = "no_supported_face"
                    else:
                        after = "review" if score < REFERENCE_SCENE_CUTOFF else "consistent"
                row = {"pair": pair, "unrelated_pair": unrelated, "kind": truth,
                       "candidate_rgb_sha256": hashlib.sha256(pixels.tobytes()).hexdigest(),
                       "phash": similarity, "same_scene": verified, "cosine": score, "before": before, "after": after}
                rows.append(row)
                print(name, pair, truth, similarity, verified, score, before, after, flush=True)
    if gpu:
        evidence["cuda_operations"] = gpu.verify_profile()
    return {"device": device.upper(), "scene_check": REFERENCE_SCENE_CHECK,
            "selection_sha256": hashlib.sha256(selection.read_bytes()).hexdigest(),
            "phash_cutoff": 60, "before_cosine_cutoff": REFERENCE_CUTOFF,
            "after_cosine_cutoff": REFERENCE_SCENE_CUTOFF, **evidence, "cohorts": cohorts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--selection", type=Path, default=Path("benchmarks/scene_check_selection.json"))
    parser.add_argument("--cache", type=Path, default=Path("artifacts/grace_cache"))
    parser.add_argument("--output", type=Path, default=Path("scene_check_cuda.json"))
    args = parser.parse_args()
    report = benchmark(args.selection, args.cache, args.device)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
