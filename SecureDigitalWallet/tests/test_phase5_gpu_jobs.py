"""Phase 5 tests: GPU Job Export/Import, Hash Validation, Path Traversal, and Isolation (Mocked GPU Results)."""
import hashlib
import io
import json
import zipfile
from PIL import Image
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend import colab_gpu
from backend.config import settings
from backend.database import db_session, init_db
from backend.gpu_jobs import mark_interrupted_colab_jobs
from backend.main import app
from mpi_engine.sources import demo_probe
from forensic_engine.metadata import inspect_image


def test_exif_reports_inconsistent_capture_and_modification_times():
    tags = Image.Exif()
    tags[272] = "Synthetic test camera"
    tags[306] = "2026:01:01 09:00:00"
    tags[36867] = "2026:01:02 09:00:00"
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), "navy").save(buffer, "JPEG", exif=tags)
    result = inspect_image(buffer.getvalue())
    assert result["status"] == "available"
    assert "EXIF modification time predates capture time." in result["flags"]
    assert not result["gps_tags_present"]


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_phase5.db"
    evidence_dir = tmp_path / "private_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "DATABASE_PATH", db_file)
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", evidence_dir)
    init_db()
    yield


def _setup_scan(client: TestClient, username: str) -> tuple[dict, str]:
    client.post(
        "/api/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "password123"},
    )
    token = client.post(
        "/api/auth/login", data={"username": username, "password": "password123"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}


    img_id = client.post(
        "/api/vault/upload",
        headers=headers,
        files={"file": ("probe.png", demo_probe(), "image/png")},
    ).json()["id"]

    scan_id = client.post(
        "/api/scans/general", headers=headers, json={"image_id": img_id, "mpi_ranks": 2}
    ).json()["scan_id"]
    return headers, scan_id


def _make_results_zip(payload: dict, arcname: str = "gpu_results/results.json") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(arcname, json.dumps(payload))
    return buf.getvalue()


def test_reference_only_report_stays_a_preview():
    client = TestClient(app)
    headers, scan_id = _setup_scan(client, "reference_only")
    report_endpoint = f"/api/evidence/scans/{scan_id}/reports"
    assert client.post(report_endpoint, headers=headers).json()["status"] == "preview_pending_gpu"
    response = client.post("/api/gpu-jobs/export", headers=headers, json={
        "scan_id": scan_id, "detector": "reference", "include_original": True,
    }).raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
    payload = {key: manifest[key] for key in (
        "job_id", "model_revision", "reference_sha256", "cosine_threshold", "scene_check",
    )}
    payload.update(gpu_device="Mock reference test device", results=[
        {"candidate_id": item["candidate_id"], "sha256": item["sha256"],
         "model_name": manifest["model_name"], "status": "no_supported_face", "cosine": None}
        for item in manifest["candidates"]
    ])
    client.post(f"/api/gpu-jobs/import/{manifest['job_id']}", headers=headers,
                files={"file": ("reference.zip", _make_results_zip(payload))}).raise_for_status()
    report = client.post(report_endpoint, headers=headers).raise_for_status().json()
    assert report["status"] == "preview_pending_gpu"
    assert not report["ready_for_review"]
    assert client.get(report["download_path"], headers=headers).status_code == 200
    consent = {"reviewed": True, "consent": True, "pdf_sha256": report["pdf_sha256"]}
    endpoint = f"/api/evidence/reports/{report['report_id']}/consent"
    assert client.post(endpoint, json=consent, headers=headers).status_code == 409
    with db_session() as conn:
        conn.execute("UPDATE nccia_reports SET status = 'ready_for_review' WHERE id = ?", (report["report_id"],))
    assert client.post(endpoint, json=consent, headers=headers).status_code == 409


def test_automatic_gpu_scan_preserves_consent_and_import_validation(monkeypatch):
    monkeypatch.delenv("SDW_KAGGLE_OWNER", raising=False)
    client = TestClient(app)
    owner, scan_id = _setup_scan(client, "automatic_gpu_owner")
    other, _ = _setup_scan(client, "automatic_gpu_other")
    endpoint = "/api/gpu-jobs/automatic/run"
    req = {"scan_id": scan_id, "detector": "general", "authorize_processing": True}
    monkeypatch.delenv("SDW_COLAB_RUNTIME", raising=False)
    assert client.post(endpoint, json=req, headers=owner).status_code == 503
    monkeypatch.setenv("SDW_COLAB_RUNTIME", "runtimes/wallet-test")
    monkeypatch.setenv("SDW_COLAB_APPROVED_RUNTIME", "1")
    seen = []
    mutate_digest = False

    def provider(job, detector, limit, progress):
        assert detector == "general" and limit > 0
        with zipfile.ZipFile(io.BytesIO(job)) as archive:
            manifest = json.loads(archive.read("gpu_job/manifest.json"))
            assert "scan_id" not in manifest and "gpu_job/reference/original" not in archive.namelist()
            for item in manifest["candidates"]:
                data = archive.read(f"gpu_job/images/{item['filename']}")
                assert hashlib.sha256(data).hexdigest() == item["sha256"]
                assert set(item) == {"candidate_id", "filename", "sha256"}
        seen.append(manifest["job_id"])
        rows = [{"candidate_id": item["candidate_id"],
                 "sha256": "invalid" if mutate_digest else item["sha256"],
                 "model_name": manifest["model_name"], "deepfake_score": 27.0, "status": "scored"}
                for item in manifest["candidates"]]
        device = "Protocol test device"
        return _make_results_zip({
            "job_id": manifest["job_id"], "gpu_device": device, "threshold": 50.0,
            "model_revision": manifest["model_revision"], "results": rows,
            "runtime_evidence": {"device": device, "cuda": "test", "torch": "test",
                                 "nvidia_smi": device, "compute_capability": [0, 0]},
            "cuda": {"grid": [14, 14], "block": [16, 16]},
            "benchmark": [{"candidate_id": row["candidate_id"],
                           "gpu": dict.fromkeys(("kernel_ms", "inference_ms", "h2d_ms", "d2h_ms"), 1)}
                          for row in rows],
        })

    monkeypatch.setattr(colab_gpu, "run_job", provider)
    assert client.post(endpoint, json=req, headers=other).status_code == 404
    assert client.post(endpoint, json={**req, "authorize_processing": False}, headers=owner).status_code == 400
    assert not seen
    mutate_digest = True
    assert client.post(endpoint, json=req, headers=owner).status_code == 400
    failed = client.get(f"/api/gpu-jobs/{seen[-1]}", headers=owner).json()
    assert failed["job"]["status"] == "failed"
    assert all(row["deepfake_score"] is None for row in failed["results"])
    mutate_digest = False
    operation = "e0e71926-6c8d-4e50-acd1-d455d85fee5d"
    request = {**req, "operation_id": operation, "decision_threshold": 25}
    assert client.post(endpoint, json={**request, "decision_threshold": 101}, headers=owner).status_code == 422
    new = client.post(endpoint, json=request, headers=owner).raise_for_status().json()
    assert new == {"job_id": seen[-1], "status": "completed", "imported_count": 2}
    assert client.post(endpoint, json=request, headers=owner).json() == new
    assert client.post(endpoint, json={**request, "decision_threshold": 30}, headers=owner).status_code == 409
    assert len(seen) == 2
    with db_session() as conn:
        conn.execute("UPDATE gpu_jobs SET status = 'running' WHERE id = ?", (seen[0],))
    mark_interrupted_colab_jobs()
    assert client.get(f"/api/gpu-jobs/{seen[0]}", headers=owner).json()["job"]["status"] == "failed"
    evidence = client.get(f"/api/evidence/scans/{scan_id}/review", headers=owner).raise_for_status().json()
    assert all(row["score"] == 27.0 and row["verified"] for row in evidence["candidates"])
    assert all(row["label"] == "Likely manipulated" for row in evidence["candidates"])
    assert evidence["threshold"] == 25
    report_endpoint = f"/api/evidence/scans/{scan_id}/reports"
    previous = client.post(report_endpoint, headers=owner).raise_for_status().json()
    assert previous["ready_for_review"]
    client.post(endpoint, json=req, headers=owner).raise_for_status()
    earlier = client.get(f"/api/gpu-jobs/{new['job_id']}", headers=owner).raise_for_status().json()
    assert all(row["deepfake_label"] == "Likely manipulated" for row in earlier["results"])
    current = client.get(f"/api/evidence/scans/{scan_id}/review", headers=owner).raise_for_status().json()
    assert all(row["label"] == "Not flagged" for row in current["candidates"])
    stale = client.post(previous["download_path"].replace("/pdf", "/consent"), headers=owner,
                        json={"reviewed": True, "consent": True, "pdf_sha256": previous["pdf_sha256"]})
    assert stale.status_code == 409 and "GPU evidence changed" in stale.json()["detail"]
    report = client.post(report_endpoint, headers=owner).raise_for_status().json()
    package = client.get(report["package_path"], headers=owner).raise_for_status()
    assert client.get(report["package_path"], headers=other).status_code == 404
    assert client.get(previous["package_path"], headers=owner).status_code == 409
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert hashlib.sha256(archive.read("evidence.pdf")).hexdigest() == report["pdf_sha256"]
        assert len(manifest["candidates"]) == 2
        assert all(hashlib.sha256(archive.read(row["file"])).hexdigest() == row["sha256"]
                   for row in manifest["candidates"])
    handoff = report["download_path"].replace("/pdf", "/consent")
    consent = {"reviewed": True, "consent": False, "pdf_sha256": report["pdf_sha256"]}
    assert client.post(handoff, headers=owner, json=consent).status_code == 400
    assert client.post(handoff, headers=owner, json={**consent, "consent": True}).json()["status"] == "simulated_handoff"


def test_gpu_export_import_and_security_checks():
    client = TestClient(app)
    h1, scan_id = _setup_scan(client, "gpu_user1")
    h2, _ = _setup_scan(client, "gpu_user2")

    # Export GPU job ZIP
    exp = client.post("/api/gpu-jobs/export", headers=h1, json={"scan_id": scan_id})
    assert exp.status_code == 200
    job_id = exp.headers["X-GPU-Job-Id"]

    with zipfile.ZipFile(io.BytesIO(exp.content), "r") as zf:
        manifest = json.loads(zf.read("gpu_job/manifest.json"))
    assert manifest["job_id"] == job_id
    assert len(manifest["candidates"]) == 2
    cand0 = manifest["candidates"][0]

    # Cross-user access rejected
    assert client.get(f"/api/gpu-jobs/{job_id}", headers=h2).status_code == 404

    # Path traversal rejected
    bad_zip = _make_results_zip({"job_id": job_id}, arcname="../evil.json")
    r_trav = client.post(
        f"/api/gpu-jobs/import/{job_id}",
        headers=h1,
        files={"file": ("evil.zip", bad_zip, "application/zip")},
    )
    assert r_trav.status_code == 400

    payload = {
        "job_id": job_id,
        "gpu_device": "Mock CUDA test device",
        "model_revision": manifest["model_revision"],
        "threshold": 50,
        "results": [
            {
                "candidate_id": candidate["candidate_id"],
                "sha256": candidate["sha256"],
                "deepfake_score": 48.5 if candidate == cand0 else 88.5,
                "model_name": "dima806/deepfake_vs_real_image_detection",
            }
            for candidate in manifest["candidates"]
        ],
    }
    good_zip = _make_results_zip(payload)
    payload["results"][0]["sha256"] = "wrong_hash"
    assert client.post(
        f"/api/gpu-jobs/import/{job_id}", headers=h1,
        files={"file": ("bad.zip", _make_results_zip(payload), "application/zip")},
    ).status_code == 400

    r_ok = client.post(
        f"/api/gpu-jobs/import/{job_id}",
        headers=h1,
        files={"file": ("good.zip", good_zip, "application/zip")},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["imported_count"] == 2

    review = client.get(f"/api/evidence/scans/{scan_id}/review", headers=h1).json()
    assert {item["forensics"]["status"] for item in review["candidates"]} == {"available", "missing"}
    assert any(item["forensics"].get("gps_tags_present") for item in review["candidates"])
    classifications = {item["score"]: (item["label"], item["review_recommended"]) for item in review["candidates"]}
    assert classifications == {48.5: ("Not flagged", True), 88.5: ("Likely manipulated", False)}
    report = client.post(f"/api/evidence/scans/{scan_id}/reports", headers=h1).json()
    assert report["status"] == "preview_unverified_gpu"
    pdf = client.get(report["download_path"], headers=h1)
    assert pdf.content.startswith(b"%PDF")
    assert hashlib.sha256(pdf.content).hexdigest() == report["pdf_sha256"]
    assert client.get(report["download_path"], headers=h2).status_code == 404
    handoff = f"/api/evidence/reports/{report['report_id']}/consent"
    consent = {"reviewed": True, "consent": False, "pdf_sha256": report["pdf_sha256"]}
    assert client.post(handoff, headers=h1, json=consent).status_code == 409
    consent["consent"] = True
    assert client.post(handoff, headers=h1, json=consent).status_code == 409
    damaged = client.post(f"/api/evidence/scans/{scan_id}/reports", headers=h1).raise_for_status().json()
    # A damaged report must fail consent even when its stored digest is unchanged.
    with db_session() as conn:
        conn.execute("UPDATE report_documents SET encrypted_pdf = ? WHERE report_id = ?",
                     (b"invalid envelope", damaged["report_id"]))
    response = client.post(f"/api/evidence/reports/{damaged['report_id']}/consent", headers=h1,
                           json={**consent, "pdf_sha256": damaged["pdf_sha256"]})
    assert response.status_code == 409

    # Duplicate import rejected
    r_dup = client.post(
        f"/api/gpu-jobs/import/{job_id}",
        headers=h1,
        files={"file": ("good.zip", good_zip, "application/zip")},
    )
    assert r_dup.status_code == 409

    face_export = client.post("/api/gpu-jobs/export", headers=h1,
                              json={"scan_id": scan_id, "detector": "face_swap"})
    assert face_export.status_code == 200
    face_job = face_export.headers["X-GPU-Job-Id"]
    with zipfile.ZipFile(io.BytesIO(face_export.content)) as archive:
        face_manifest = json.loads(archive.read("gpu_job/manifest.json"))
    assert face_manifest["model_name"] == "Sowaiba01/deepguard-ai"
    payload.update(job_id=face_job, model_revision="unexpected")
    payload["results"] = [
        {"candidate_id": candidate["candidate_id"], "sha256": candidate["sha256"],
         "deepfake_score": None, "status": "no_supported_face", "model_name": face_manifest["model_name"]}
        for candidate in face_manifest["candidates"]
    ]
    face_import = f"/api/gpu-jobs/import/{face_job}"
    def submit_face_results():
        return client.post(face_import, headers=h1, files={"file": ("face.zip", _make_results_zip(payload), "application/zip")})
    assert submit_face_results().status_code == 400
    payload["model_revision"] = face_manifest["model_revision"]
    payload["results"][0].update(deepfake_score=30.0, status="scored", view_scores=[20.0, 92.0])
    assert submit_face_results().status_code == 400
    payload["results"][0]["deepfake_score"] = 20.0
    assert submit_face_results().status_code == 200
    review = client.get(f"/api/evidence/scans/{scan_id}/review", headers=h1).json()
    assert {item["label"] for item in review["candidates"]} == {
        "Uncertain / No supported face detected", "Uncertain / Face crop and full image disagree",
    }

    reference_request = {"scan_id": scan_id, "detector": "reference", "include_original": True}
    assert client.post("/api/gpu-jobs/export", headers=h1,
                       json={**reference_request, "include_original": False}).status_code == 400
    assert client.post("/api/gpu-jobs/export", headers=h2, json=reference_request).status_code == 404
    reference_export = client.post("/api/gpu-jobs/export", headers=h1, json=reference_request)
    assert reference_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(reference_export.content)) as archive:
        reference_manifest = json.loads(archive.read("gpu_job/manifest.json"))
        reference_image = archive.read("gpu_job/reference/original")
        assert hashlib.sha256(reference_image).hexdigest() == reference_manifest["reference_sha256"]
    reference_job = reference_manifest["job_id"]
    results = {
        "job_id": reference_job, "gpu_device": "Mock reference test device",
        "model_revision": reference_manifest["model_revision"],
        "reference_sha256": "incorrect", "cosine_threshold": reference_manifest["cosine_threshold"],
        "results": [
            {"candidate_id": item["candidate_id"], "sha256": item["sha256"],
             "model_name": reference_manifest["model_name"], "status": "scored", "cosine": score}
            for item, score in zip(reference_manifest["candidates"], (.52, .75), strict=True)
        ],
    }
    reference_endpoint = f"/api/gpu-jobs/import/{reference_job}"
    assert client.post(reference_endpoint, headers=h1, files={"file": ("reference.zip", _make_results_zip(results))}).status_code == 400
    results["reference_sha256"] = reference_manifest["reference_sha256"]
    assert client.post(reference_endpoint, headers=h1, files={"file": ("reference.zip", _make_results_zip(results))}).status_code == 400
    results["scene_check"] = reference_manifest["scene_check"]
    assert client.post(reference_endpoint, headers=h1, files={"file": ("reference.zip", _make_results_zip(results))}).status_code == 200
    after_reference = client.get(f"/api/evidence/scans/{scan_id}/review", headers=h1).json()
    assert {(item["id"], item["score"], item["label"]) for item in after_reference["candidates"]} == {
        (item["id"], item["score"], item["label"]) for item in review["candidates"]
    }
    assert {item["reference"]["label"] for item in after_reference["candidates"]} == {
        "Face mismatch · manual review", "Faces consistent",
    }
    assert {item["reference"]["threshold"] for item in after_reference["candidates"]} == {.55}

    second_export = client.post("/api/gpu-jobs/export", headers=h1, json=reference_request)
    results["job_id"] = second_export.headers["X-GPU-Job-Id"]
    results["results"][0].update(status="scene_unverified", cosine=None)
    second_endpoint = f"/api/gpu-jobs/import/{results['job_id']}"
    assert client.post(second_endpoint, headers=h1, files={"file": ("reference.zip", _make_results_zip(results))}).status_code == 200
    after_scene_check = client.get(f"/api/evidence/scans/{scan_id}/review", headers=h1).json()
    assert {item["reference"]["label"] for item in after_scene_check["candidates"]} == {
        "Same scene unverified · face comparison skipped", "Faces consistent",
    }

    gend_export = client.post("/api/gpu-jobs/export", headers=h1, json={"scan_id": scan_id, "detector": "gend"})
    assert gend_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(gend_export.content)) as archive:
        assert "gpu_job/reference/original" not in archive.namelist()
        gend_manifest = json.loads(archive.read("gpu_job/manifest.json"))
    assert gend_manifest["model_name"] == "yermandy/GenD_CLIP_L_14"
    gend_result = {
        "job_id": gend_manifest["job_id"], "gpu_device": "Test device", "threshold": 60,
        "model_revision": gend_manifest["model_revision"], "results": [
            {"candidate_id": item["candidate_id"], "sha256": item["sha256"], "model_name": gend_manifest["model_name"],
             "status": status, "deepfake_score": score, "landmark_recovery": status == "scored"}
            for item, (status, score) in zip(gend_manifest["candidates"],
                                             (("scored", 73.5), ("no_supported_face", None)), strict=True)
        ],
    }
    gend_endpoint = f"/api/gpu-jobs/import/{gend_result['job_id']}"
    assert client.post(gend_endpoint, headers=h1, files={"file": ("gend.zip", _make_results_zip(gend_result))}).status_code == 400
    gend_result["threshold"] = gend_manifest["threshold"]
    assert client.post(gend_endpoint, headers=h1, files={"file": ("gend.zip", _make_results_zip(gend_result))}).status_code == 400
    gend_result["gend_policy"] = gend_manifest["gend_policy"]
    assert client.post(gend_endpoint, headers=h1, files={"file": ("gend.zip", _make_results_zip(gend_result))}).status_code == 400
    gend_result["results"][0]["view_scores"] = [73.5] * 6
    assert client.post(gend_endpoint, headers=h1, files={"file": ("gend.zip", _make_results_zip(gend_result))}).status_code == 200
    final_review = client.get(f"/api/evidence/scans/{scan_id}/review", headers=h1).json()
    assert {item["label"] for item in final_review["candidates"]} == {
        "Likely manipulated", "Uncertain / No supported face detected",
    }
    recovered, = [item for item in final_review["candidates"] if item["recovered_alignment"]]
    assert recovered["review_recommended"]
    from forensic_engine.detector_spec import (
        DINO_WEIGHTS_SHA256, GRACE_WEIGHTS_SHA256, combine_still_photo_scores, combine_video_scores,
    )

    video_export = client.post("/api/gpu-jobs/export", headers=h1,
                               json={"scan_id": scan_id, "detector": "gend_grace"})
    assert video_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(video_export.content)) as archive:
        assert "gpu_job/reference/original" not in archive.namelist()
        video_manifest = json.loads(archive.read("gpu_job/manifest.json"))
    video_rows = gend_result["results"]
    video_rows[0].update(gend_score=73.5, grace_logit=1.8, deepfake_score=0.0)
    video_rows[1].update(gend_score=None, grace_logit=None)
    video_results = {**gend_result, **{key: video_manifest[key] for key in
                     ("job_id", "threshold", "gend_policy", "grace_revision")},
                     "grace_weights_sha256": GRACE_WEIGHTS_SHA256}
    video_endpoint = f"/api/gpu-jobs/import/{video_manifest['job_id']}"

    def import_video():
        return client.post(video_endpoint, headers=h1,
                           files={"file": ("video.zip", _make_results_zip(video_results))})

    assert import_video().status_code == 400
    video_rows[0]["deepfake_score"] = combine_video_scores(73.5, 1.8)
    assert import_video().status_code == 200

    photo_export = client.post("/api/gpu-jobs/export", headers=h1,
                               json={"scan_id": scan_id, "detector": "still_photo"})
    assert photo_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(photo_export.content)) as archive:
        assert "gpu_job/reference/original" not in archive.namelist()
        photo_manifest = json.loads(archive.read("gpu_job/manifest.json"))
    photo_results = {**video_results, **{key: photo_manifest[key] for key in
                                        ("job_id", "threshold", "gend_policy", "dino_revision")},
                     "dino_weights_sha256": DINO_WEIGHTS_SHA256}
    photo_endpoint = f"/api/gpu-jobs/import/{photo_manifest['job_id']}"

    def import_photo():
        return client.post(photo_endpoint, headers=h1,
                           files={"file": ("photo.zip", _make_results_zip(photo_results))})

    photo_score = combine_still_photo_scores(video_rows[0]["deepfake_score"], 85.0)
    video_rows[0].update(dino_score=85.0, dino_view_scores=[84.0] * 6, deepfake_score=photo_score)
    video_rows[1]["dino_score"] = None
    assert import_photo().status_code == 400
    video_rows[0]["dino_view_scores"] = [85.0] * 6
    assert import_photo().status_code == 200
    assert {item["reference"]["label"] for item in final_review["candidates"]} == {
        "Same scene unverified · face comparison skipped", "Faces consistent",
    }
