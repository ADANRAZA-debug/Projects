"""Run a digest-bound wallet GenD job on CUDA without a reference image."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import torch
from PIL import Image, UnidentifiedImageError

from forensic_engine import gend_face
from forensic_engine.detector_spec import (
    GEND_GRACE_VIDEO_CUTOFF, GEND_GRACE_VIDEO_POLICY, GEND_MULTIVIEW_CUTOFF,
    GEND_MULTIVIEW_POLICIES, GEND_RECOVERY_POLICY, GRACE_REVISION, GRACE_WEIGHTS_SHA256, combine_video_scores,
    DINO_REVISION, DINO_WEIGHTS_SHA256, STILL_PHOTO_POLICY, combine_still_photo_scores,
    GEND_DINO_RESCUE_POLICY, GEND_REVIEW_POLICY, corroborated_gend_score, reviewed_gend_score,
    GEND_DEEPGUARD_POLICY, FACE_SWAP_REVISION, FACE_SWAP_WEIGHTS_SHA256, deepguard_corroborated_score,
    GEND_DEEPGUARD_CONTEXT_POLICY, GEND_CONSENSUS_POLICY, GEND_PAIRED_POLICY,
)


def run(job, output, cache):
    if not torch.cuda.is_available():
        raise RuntimeError("Select an NVIDIA CUDA runtime.")
    results = []
    with ZipFile(job) as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
        policy = manifest.get("gend_policy")
        still_photo = policy == STILL_PHOTO_POLICY
        rescue = policy == GEND_DINO_RESCUE_POLICY
        view_consensus = policy == GEND_CONSENSUS_POLICY
        paired_review = policy == GEND_PAIRED_POLICY
        context_review = policy == GEND_DEEPGUARD_CONTEXT_POLICY or view_consensus or paired_review
        deepguard_review = policy == GEND_DEEPGUARD_POLICY or context_review
        review = policy == GEND_REVIEW_POLICY or deepguard_review
        uses_dino = still_photo or rescue or review
        combined = policy == GEND_GRACE_VIDEO_POLICY or still_photo
        uses_grace = combined or review
        if policy is not None and policy not in GEND_MULTIVIEW_POLICIES and not (uses_grace or rescue):
            raise ValueError("Export a fresh GenD job for this worker.")
        cutoff = GEND_MULTIVIEW_CUTOFF if policy else gend_face.CUTOFF
        if combined:
            cutoff = GEND_GRACE_VIDEO_CUTOFF
        if uses_grace:
            if manifest.get("grace_revision") != GRACE_REVISION:
                raise ValueError("Export a fresh GenD + GRACE job for this worker.")
            from forensic_engine.grace_review import GraceReview
            grace = GraceReview(cache / "grace")
        if (manifest.get("model_name"), manifest.get("model_revision"), manifest.get("threshold")) != (
            gend_face.MODEL, gend_face.REVISION, cutoff,
        ):
            raise ValueError("Export a GenD face-swap job from the wallet.")
        if uses_dino:
            if manifest.get("dino_revision") != DINO_REVISION:
                raise ValueError("Export a fresh still-photo review job from the wallet.")
            from forensic_engine.gend_dino import DinoFaceDetector
            dino = DinoFaceDetector(cache)
        if deepguard_review:
            if manifest.get("deepguard_revision") != FACE_SWAP_REVISION:
                raise ValueError("Export a fresh DeepGuard corroboration job for this worker.")
            from forensic_engine.face_swap import FaceSwapDetector
            deepguard = FaceSwapDetector(cache / "deepguard", "cuda")
        detector = gend_face.GenDFaceDetector(cache)
        recovery = policy == GEND_RECOVERY_POLICY or uses_grace or rescue
        for item in manifest["candidates"]:
            name = PurePosixPath(item["filename"])
            if name.name != str(name) or str(name) in {".", ".."} or "\\" in str(name):
                raise ValueError("Invalid candidate filename.")
            payload = archive.read(f"gpu_job/images/{name}")
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError(f"Candidate digest mismatch for {name}.")
            row = {key: item[key] for key in ("candidate_id", "sha256")}
            row.update(model_name=gend_face.MODEL, deepfake_score=None, status="unreadable")
            contexts = gend_face.MULTIVIEW_CONTEXTS if policy else (1.3,)
            if recovery:
                row["landmark_recovery"] = False
            if uses_dino:
                row["dino_score"] = None
            try:
                crops = detector.prepare_views(payload, contexts)
                if crops is None and recovery:
                    crops = detector.recover_views(payload, contexts)
                    row["landmark_recovery"] = crops is not None
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
                pass
            else:
                if crops is None:
                    row["status"] = "no_supported_face"
                else:
                    if policy:
                        score, inference_ms, views = detector.score_multiview(crops)
                        row["view_scores"] = views
                    else:
                        score, inference_ms = detector.score(crops[0])
                    row.update(status="scored", deepfake_score=score, cuda_inference_ms=inference_ms)
                    if uses_dino:
                        row["dino_score"], row["dino_cuda_inference_ms"], row["dino_view_scores"] = (
                            dino.score_multiview(crops)
                        )
            if rescue:
                row["gend_score"] = row["deepfake_score"]
                row["deepfake_score"] = corroborated_gend_score(row["gend_score"], row.get("view_scores"),
                                                                 row.get("dino_view_scores"))
            if uses_grace:
                row["gend_score"] = row["deepfake_score"]
                try:
                    row["grace_logit"] = grace.logit(payload)
                except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
                    row["grace_logit"] = None
                if review:
                    row["deepfake_score"] = reviewed_gend_score(row["gend_score"], row.get("view_scores"),
                                                               row.get("dino_view_scores"), row["grace_logit"])
                    if deepguard_review:
                        views = None
                        if row["deepfake_score"] is not None and row["deepfake_score"] < cutoff:
                            try:
                                pixels = deepguard.prepare(payload)
                                if pixels is not None:
                                    _, metrics = deepguard.score(pixels)
                                    views = [100 * value for value in metrics["view_scores"]]
                            except (UnidentifiedImageError, Image.DecompressionBombError, OSError, cv2.error):
                                pass
                        row["deepguard_views"] = views
                        row["deepfake_score"] = deepguard_corroborated_score(
                            row["gend_score"], row.get("view_scores"), row.get("dino_view_scores"), row["grace_logit"], views,
                            context_review=context_review, require_view_consensus=view_consensus, paired_review=paired_review)
                else:
                    row["deepfake_score"] = combine_video_scores(row["gend_score"], row["grace_logit"])
                    if still_photo:
                        row["deepfake_score"] = combine_still_photo_scores(row["deepfake_score"], row["dino_score"])
                if row["deepfake_score"] is not None:
                    row["status"] = "scored"
            results.append(row)
            print(name, row["status"], row["deepfake_score"], flush=True)
    report = {"job_id": manifest["job_id"], "gpu_device": torch.cuda.get_device_name(0),
              "model_revision": gend_face.REVISION, "threshold": cutoff,
              **({"gend_policy": policy} if policy else {}),
              "cuda": {"version": torch.version.cuda, "weights_sha256": gend_face.WEIGHTS_SHA256}, "results": results}
    if uses_grace:
        report.update(grace_revision=GRACE_REVISION, grace_weights_sha256=GRACE_WEIGHTS_SHA256)
    if uses_dino:
        report.update(dino_revision=DINO_REVISION, dino_weights_sha256=DINO_WEIGHTS_SHA256)
    if deepguard_review:
        report.update(deepguard_revision=FACE_SWAP_REVISION, deepguard_weights_sha256=FACE_SWAP_WEIGHTS_SHA256)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("gpu_results/results.json", json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--output", type=Path, default=Path("gend_gpu_results.zip"))
    parser.add_argument("--cache", type=Path, default=Path("standalone_comparison_cache"))
    args = parser.parse_args()
    run(args.job, args.output, args.cache)
