"""Freeze fresh DeepFakeFace pairs and verify them through the wallet's batch endpoint."""
import argparse
import hashlib
from io import BytesIO
import json
import logging
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image

from backend.config import BASE_DIR, settings
from backend.fingerprint import compute_phash
from backend.kaggle_gpu import MAX_IMAGE_BYTES


DATASET = "OpenRL/DeepFakeFace"
REVISION = "eb2a54fbf2567790bd3dc61d09fdaade6bb6c31c"
SEED = b"cs426-kaggle-wallet-independent-v1:"


def prepare(directory, prior=()):
    from benchmarks.compare_face_swap_models import RemoteZip

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "manifest.json"
    if path.exists():
        return
    previous = "\n".join(file.read_text(encoding="utf-8") for file in (BASE_DIR / "benchmarks").glob("*.json"))
    for collection in prior:
        previous += "\n" + (collection / "manifest.json").read_text(encoding="utf-8")
    names = set(re.findall(r"[0-9]+_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.jpg", previous))
    prior_digests = set(re.findall(r"\b[a-f0-9]{64}\b", previous))
    url = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}"
    entries, fingerprints, digests = [], [], set()
    excluded_views = [int(compute_phash(BytesIO(path.read_bytes())), 16)
                      for collection in prior for path in collection.glob("*.jpg")]
    seed = SEED + b"followup:" + b"next:" * (len(prior) - 1) if prior else SEED
    prefix = ("K", "F", "G", "H", "J")[min(len(prior), 4)]
    total_size = 0
    with ZipFile(RemoteZip(url + "/wiki.zip")) as genuine, ZipFile(RemoteZip(url + "/insight.zip")) as swapped:
        shared = {name.removeprefix("insight/") for name in swapped.namelist() if name.endswith(".jpg")}
        eligible = (name.removeprefix("wiki/") for name in genuine.namelist()
                    if name.startswith("wiki/") and name.endswith(".jpg") and Path(name).name not in names
                    and name.removeprefix("wiki/") in shared)
        for name in sorted(eligible, key=lambda value: hashlib.sha256(seed + value.encode()).digest()):
            photos = [genuine.read("wiki/" + name), swapped.read("insight/" + name)]
            pair_size = sum(map(len, photos))
            if total_size + pair_size > MAX_IMAGE_BYTES:
                continue
            hashes = [hashlib.sha256(photo).hexdigest() for photo in photos]
            if hashes[0] == hashes[1] or any(digest in prior_digests or digest in digests for digest in hashes):
                continue
            perceptual = [int(compute_phash(BytesIO(photo)), 16) for photo in photos]
            if any((candidate ^ other).bit_count() <= 6 for candidate in perceptual for other in fingerprints + excluded_views):
                continue
            pair = len(entries) // 2 + 1
            for truth, archive, digest, photo in zip(("real", "swap"), ("wiki", "insight"), hashes, photos):
                file = f"{prefix}{pair:02d}-{truth}.jpg"
                (directory / file).write_bytes(photo)
                entries.append({"file": file, "truth": truth, "archive_member": f"{archive}/{name}", "sha256": digest})
            fingerprints.extend(perceptual)
            digests.update(hashes)
            total_size += pair_size
            if len(entries) == 12:
                break
    if len(entries) < 4:
        raise RuntimeError("Too few eligible independent photos for a balanced test.")
    path.write_text(json.dumps({"dataset": DATASET, "revision": REVISION, "images": len(entries),
                               "selection": "Preselected paired source files after excluding prior IDs and digests; pHash screening across pairs.",
                               "entries": entries}, indent=2) + "\n", encoding="utf-8")
    print(f"Froze {len(entries)} images ({total_size} bytes).", flush=True)


def run(directory, output, *, preflight=False, detector="gend"):
    from fastapi.testclient import TestClient
    from backend.database import db_session
    from backend.kaggle_gpu import ACCELERATORS, accelerator
    from backend.main import app

    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    with TemporaryDirectory(prefix="wallet-holdout-") as location:
        settings.DATABASE_PATH = Path(location) / "wallet.db"
        settings.PRIVATE_EVIDENCE_DIR = Path(location) / "private"
        settings.PRIVATE_EVIDENCE_DIR.mkdir()
        with TestClient(app) as client:
            account = {"username": "kaggle_holdout", "email": "holdout@example.com", "password": "disposable-only"}
            client.post("/api/auth/register", json=account).raise_for_status()
            token = client.post("/api/auth/login", data=account).raise_for_status().json()["access_token"]
            client.headers["Authorization"] = "Bearer " + token
            if not preflight:
                status = client.post("/api/gpu-jobs/automatic/reconnect").raise_for_status().json()
                if status["state"] != "Connected" or status.get("provider") != "Kaggle GPU":
                    raise SystemExit(status["message"])
            candidates = {}
            for entry in manifest["entries"]:
                data = (directory / entry["file"]).read_bytes()
                assert hashlib.sha256(data).hexdigest() == entry["sha256"]
                with Image.open(BytesIO(data)) as photo:
                    media_type = Image.MIME[photo.format]
                image = client.post("/api/vault/upload", files={"file": (entry["file"], data, media_type)})
                image_id = image.raise_for_status().json()["id"]
                client.post("/api/sources/instagram", json={"image_id": image_id, "authorized": True}).raise_for_status()
                candidates[image_id] = entry
            matched_ids, batch_scan = {}, None
            for image_id in candidates:
                scan = client.post("/api/scans/custom", json={"image_id": image_id, "mpi_ranks": 2,
                                   "categories": ["instagram"]}).raise_for_status().json()["scan_id"]
                batch_scan = batch_scan or scan
                details = client.get(f"/api/scans/{scan}").raise_for_status().json()
                exact = next(row for row in details["matches"] if row["source_ref"] == "IG-LOCAL/item/" + image_id
                             and row["is_exact_match"])
                matched_ids[exact["id"]] = image_id
            # Assemble one disposable validation batch from the exact MPI matches above.
            with db_session() as conn:
                for candidate in matched_ids:
                    conn.execute("UPDATE scan_matches SET scan_id = ? WHERE id = ?", (batch_scan, candidate))
                for row in conn.execute("SELECT id FROM scan_matches WHERE scan_id = ?", (batch_scan,)).fetchall():
                    if row["id"] not in matched_ids:
                        conn.execute("DELETE FROM scan_matches WHERE id = ?", (row["id"],))
            if preflight:
                from backend.gpu_jobs import ExportJobRequest, build_gpu_job
                from backend.kaggle_gpu import write_batch

                with db_session() as conn:
                    owner = conn.execute("SELECT id FROM users WHERE username = ?", (account["username"],)).fetchone()["id"]
                _, archive = build_gpu_job(ExportJobRequest(scan_id=batch_scan, detector=detector, authorize_processing=True),
                                           {"id": owner}, remote=True)
                write_batch(Path(location), archive.getvalue(), detector, "wallet-preflight/sdw-dry-run")
                print(f"Verified {len(matched_ids)} exact MPI matches and candidate-only batch packaging locally.", flush=True)
                return
            device = ACCELERATORS[accelerator()]
            report_path = f"/api/evidence/scans/{batch_scan}/reports"
            previous = client.post(report_path).raise_for_status().json()
            assert previous["status"] == "preview_pending_gpu"
            print(f"Submitting {len(matched_ids)} MPI-confirmed candidates in one {device} batch.", flush=True)
            response = client.post("/api/gpu-jobs/automatic/run", json={"scan_id": batch_scan, "detector": detector,
                                   "authorize_processing": True, "public_research_inputs": True})
            if response.is_error:
                raise SystemExit(response.json().get("detail", "Wallet GPU batch failed."))
            job = response.json()
            recorded = client.get(f"/api/gpu-jobs/{job['job_id']}").raise_for_status().json()
            assert job["imported_count"] == len(matched_ids)
            telemetry = json.loads(recorded["job"]["telemetry_json"])
            classifier_components = telemetry.pop("classifier_components", {})
            threshold = telemetry["threshold"]
            assert device in telemetry["runtime_evidence"]["device"].split()
            assert telemetry["result_provenance"] == "kaggle_hmac_v1"
            assert client.post(previous["download_path"].replace("/pdf", "/consent"), json={
                "reviewed": True, "consent": True, "pdf_sha256": previous["pdf_sha256"],
            }).status_code == 409
            report = client.post(report_path).raise_for_status().json()
            pdf = client.get(report["download_path"]).raise_for_status().content
            assert hashlib.sha256(pdf).hexdigest() == report["pdf_sha256"]
            handoff_path = report["download_path"].replace("/pdf", "/consent")
            consent = {"reviewed": True, "consent": True, "pdf_sha256": report["pdf_sha256"]}
            if report["ready_for_review"]:
                assert client.post(handoff_path, json={**consent, "consent": False}).status_code == 400
                handoff = client.post(handoff_path, json=consent).raise_for_status().json()["status"]
            else:
                assert report["status"] == "preview_unscored_gpu"
                assert client.post(handoff_path, json=consent).status_code == 409
                handoff = report["status"]
            rows = []
            for match in recorded["results"]:
                item = candidates[matched_ids[match["id"]]]
                score = match["deepfake_score"]
                swap = item["truth"] == "swap"
                alert = score is not None and score >= threshold
                outcome = "unscored" if score is None else ("TP" if alert else "FN") if swap else ("FP" if alert else "TN")
                components = classifier_components.get(match["id"], {})
                rows.append({**item, "score": score, "outcome": outcome, **components})
    counts = Counter(row["outcome"] for row in rows)
    results = {"dataset": manifest["dataset"], "revision": manifest["revision"], "detector": detector, "references_supplied": False,
               "threshold": threshold, "images": len(rows), "job_id": job["job_id"], "kaggle_gpu": device,
               "accuracy_percent": round(100 * (counts["TP"] + counts["TN"]) / len(rows), 2),
               "outcomes": {outcome: counts[outcome] for outcome in ("TP", "TN", "FP", "FN", "unscored")},
               "telemetry": telemetry, "rows": rows,
               "workflow": {"mpi_exact_matches": len(matched_ids), "mpi_ranks": 2,
                            "manifest_sha256": hashlib.sha256((directory / "manifest.json").read_bytes()).hexdigest(),
                            "pdf_sha256": report["pdf_sha256"], "handoff": handoff}}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results["outcomes"]))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--exclude-prior", type=Path, action="append", default=[])
    parser.add_argument("--detector", choices=("face_swap", "gend", "gend_grace", "still_photo", "gend_rescue", "gend_review", "gend_deepguard", "gend_context", "gend_consensus", "gend_paired"), default="gend")
    parser.add_argument("--output", type=Path, default=Path("artifacts/gpu-automation/kaggle-gpu-holdout.json"))
    args = parser.parse_args()
    if args.prepare_only:
        prepare(args.directory, args.exclude_prior)
    else:
        run(args.directory, args.output, preflight=args.preflight, detector=args.detector)
