"""Replay the verified two-cohort comparison through the shipping wallet worker."""

import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

from forensic_engine.detector_spec import (
    GEND_MODEL, GEND_MULTIVIEW_CUTOFF, GEND_RECOVERY_POLICY, GEND_REVISION, aggregate_gend_views,
)
from scripts.run_gend_gpu_job import run


def main():
    comparison = Path("gend_fusion_cuda.json")
    earlier = json.loads(comparison.read_bytes())
    cache = Path("gend_fusion_cache")
    image_zip, result_zip = Path("gend_recovery_job.zip"), Path("gend_recovery_results.zip")
    manifest = {"job_id": "gend-recovery-v2", "model_name": GEND_MODEL, "model_revision": GEND_REVISION,
                "threshold": GEND_MULTIVIEW_CUTOFF, "gend_policy": GEND_RECOVERY_POLICY, "candidates": []}
    with ZipFile(image_zip, "w") as archive:
        for row in earlier["rows"]:
            name = row["id"] + ".jpg"
            photo = (cache / "photos" / row["id"]).read_bytes()
            assert hashlib.sha256(photo).hexdigest() == row["sha256"]
            archive.writestr("gpu_job/images/" + name, photo)
            manifest["candidates"].append({"candidate_id": row["id"], "sha256": row["sha256"], "filename": name})
        archive.writestr("gpu_job/manifest.json", json.dumps(manifest))
    run(image_zip, result_zip, cache)
    with ZipFile(result_zip) as archive:
        worker = json.loads(archive.read("gpu_results/results.json"))
    by_id = {row["candidate_id"]: row for row in worker["results"]}
    assert len(by_id) == len(earlier["rows"]) and "T4" in worker["gpu_device"].split()
    for row in earlier["rows"]:
        actual = by_id[row["id"]]
        assert actual["sha256"] == row["sha256"]
        assert actual["landmark_recovery"] == row["landmark_recovery"]
        expected = aggregate_gend_views(row["clip_scores"]) if row["landmark_recovery"] else row["before_score"]
        score = actual["deepfake_score"]
        assert (score is None) == (expected is None)
        if score is not None:
            assert math.isclose(score, expected, rel_tol=0, abs_tol=.10)
            assert (score >= GEND_MULTIVIEW_CUTOFF) == (expected >= GEND_MULTIVIEW_CUTOFF)
    print(f"Wallet worker verified {len(by_id)} matching inputs on {worker['gpu_device']}.")


if __name__ == "__main__":
    main()
