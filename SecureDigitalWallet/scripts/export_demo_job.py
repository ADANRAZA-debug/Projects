"""Create a synthetic-image GPU job in an isolated demonstration wallet."""
import argparse
import hashlib
import json
import uuid
from pathlib import Path
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app
from mpi_engine.sources import demo_probe


def export_demo(client, folder):
    folder.mkdir(parents=True, exist_ok=True)
    username = f"demo_{uuid.uuid4().hex[:10]}"
    password = uuid.uuid4().hex
    client.post("/api/auth/register", json={"username": username, "email": f"{username}@example.com",
                                           "password": password}).raise_for_status()
    login = client.post("/api/auth/login", data={"username": username, "password": password}).raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    original = demo_probe()
    (folder / "demo-probe.png").write_bytes(original)
    image = client.post("/api/vault/upload", headers=headers,
                        files={"file": ("demo-probe.png", original, "image/png")}).raise_for_status().json()
    scan = client.post("/api/scans/general", headers=headers,
                       json={"image_id": image["id"], "mpi_ranks": 2}).raise_for_status().json()
    job = client.post("/api/gpu-jobs/export", headers=headers,
                      json={"scan_id": scan["scan_id"]}).raise_for_status()
    (folder / "gpu_job.zip").write_bytes(job.content)
    (folder / "job_reference.json").write_text(json.dumps({
        "job_id": job.headers["X-GPU-Job-Id"], "scan_id": scan["scan_id"],
    }, indent=2), encoding="utf-8")
    # The local-only launcher can use these disposable credentials to import this exact job.
    (folder / "demo_login.json").write_text(json.dumps({"username": username, "password": password}), encoding="utf-8")
    print(f"Exported {scan['qualified_matches_count']} synthetic candidates to {folder / 'gpu_job.zip'}")


def finish_demo(client, folder, results_path):
    reference = json.loads((folder / "job_reference.json").read_text(encoding="utf-8"))
    credentials = json.loads((folder / "demo_login.json").read_text(encoding="utf-8"))
    token = client.post("/api/auth/login", data=credentials).raise_for_status().json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    with ZipFile(folder / "gpu_job.zip") as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
    if not manifest["candidates"] or any(not candidate["source_ref"].startswith(("SW-CORPUS/", "SM-CORPUS/"))
                                         for candidate in manifest["candidates"]):
        raise ValueError("This automated handoff is limited to the generated demonstration job.")
    job_id, scan_id = reference["job_id"], reference["scan_id"]
    raw_results = results_path.read_bytes()
    with ZipFile(results_path) as archive:
        results = json.loads(archive.read("gpu_results/results.json"))
    if results["job_id"] != job_id:
        raise ValueError("The result ZIP belongs to a different job.")
    job_endpoint = f"/api/gpu-jobs/{job_id}"
    job = client.get(job_endpoint, headers=headers).raise_for_status().json()["job"]
    if job["status"] != "completed":
        client.post(f"/api/gpu-jobs/import/{job_id}", headers=headers,
                    files={"file": (results_path.name, raw_results, "application/zip")}).raise_for_status()
    review_base = f"/api/evidence/scans/{scan_id}"
    scan = client.get(f"/api/scans/{scan_id}", headers=headers).raise_for_status().json()
    review = client.get(f"{review_base}/review", headers=headers).raise_for_status().json()
    score_by_id = {item["candidate_id"]: (item["sha256"], item["deepfake_score"]) for item in results["results"]}
    if not all(item["verified"] and score_by_id.get(item["id"]) == (item["sha256"], item["score"])
               for item in review["candidates"]) or len(review["candidates"]) != len(score_by_id):
        raise ValueError("Wallet evidence does not agree with the result archive.")
    report = client.post(f"{review_base}/reports", headers=headers).raise_for_status().json()
    pdf = client.get(report["download_path"], headers=headers).raise_for_status().content
    if not report["ready_for_review"] or hashlib.sha256(pdf).hexdigest() != report["pdf_sha256"]:
        raise ValueError("The report is not ready or its digest did not match.")
    handoff = client.post(f"/api/evidence/reports/{report['report_id']}/consent", headers=headers,
                          json={"reviewed": True, "consent": True, "pdf_sha256": report["pdf_sha256"]},
                          ).raise_for_status().json()
    audit = client.get("/api/audit/verify", headers=headers).raise_for_status().json()
    if not audit["valid"]:
        raise ValueError("The wallet audit chain did not verify.")
    proof = {"job_id": job_id, "scan_id": scan_id, "mpi": scan["details"],
             "results_zip_sha256": hashlib.sha256(raw_results).hexdigest(), "cuda_worker": results,
             "review": review, "report": report, "handoff": handoff, "audit": audit}
    (folder / "evidence-final.pdf").write_bytes(pdf)
    (folder / "automated-demo-proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(f"Verified {len(score_by_id)} candidates, PDF {report['pdf_sha256']}, {handoff['status']}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Use an already running local wallet over HTTP.")
    parser.add_argument("--output", type=Path, default=Path("artifacts/demo"))
    parser.add_argument("--finish-synthetic-demo", type=Path, metavar="RESULT_ZIP",
                        help="Import the CUDA ZIP and record a handoff for the synthetic demo.")
    args = parser.parse_args()
    folder = args.output.resolve()
    def run(client):
        if args.finish_synthetic_demo:
            finish_demo(client, folder, args.finish_synthetic_demo)
        else:
            export_demo(client, folder)

    if args.url:
        with httpx.Client(base_url=args.url, timeout=150) as client:
            run(client)
        return
    settings.DATABASE_PATH = folder / "wallet.db"
    settings.PRIVATE_EVIDENCE_DIR = folder / "private"
    settings.PRIVATE_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with TestClient(app) as client:
        run(client)


if __name__ == "__main__":
    main()
