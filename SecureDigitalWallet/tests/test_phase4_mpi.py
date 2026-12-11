"""Phase 4 tests: MPI Distributed Search, General Scan, Custom Scan, and Isolation."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.database import db_session, init_db
from backend.main import app
from backend.storage import original_path
from mpi_engine.sources import candidate_bytes, demo_probe


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_phase4.db"
    evidence_dir = tmp_path / "private_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "DATABASE_PATH", db_file)
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", evidence_dir)
    init_db()
    yield


def _register_and_upload(client: TestClient, username: str) -> tuple[dict, str]:
    client.post(
        "/api/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "password123"},
    )
    token = client.post(
        "/api/auth/login", data={"username": username, "password": "password123"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res = client.post(
        "/api/vault/upload",
        headers=headers,
        files={"file": ("probe.png", demo_probe(), "image/png")},
    )
    return headers, res.json()["id"]


def test_general_scan_all_four_categories_and_mpi_ranks():
    client = TestClient(app)
    headers, image_id = _register_and_upload(client, "mpi_user1")

    res = client.post(
        "/api/scans/general",
        headers=headers,
        json={"image_id": image_id, "mpi_ranks": 2},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["mode"] == "general"
    assert data["mpi_ranks"] == 2
    assert len(data["source_statuses"]) == 4
    assert len(data["rank_stats"]) == 2
    assert data["qualified_matches_count"] == 2
    assert {match["exact_sha256_match"] for match in data["matches"]} == {True, False}
    assert all(match["similarity_score"] >= 60 for match in data["matches"])


def test_custom_scan_scope_and_validation():
    client = TestClient(app)
    headers, image_id = _register_and_upload(client, "mpi_user2")

    # Empty categories rejected
    r_empty = client.post(
        "/api/scans/custom",
        headers=headers,
        json={"image_id": image_id, "categories": [], "mpi_ranks": 2},
    )
    assert r_empty.status_code == 400

    # Invalid category rejected
    r_bad = client.post(
        "/api/scans/custom",
        headers=headers,
        json={"image_id": image_id, "categories": ["invalid_source"], "mpi_ranks": 2},
    )
    assert r_bad.status_code == 400

    # Valid single-category custom scan (dark_web only -> 0 matches, 1 category)
    r_ok = client.post(
        "/api/scans/custom",
        headers=headers,
        json={"image_id": image_id, "categories": ["dark_web"], "mpi_ranks": 2},
    )
    assert r_ok.status_code == 201
    data = r_ok.json()
    assert data["categories"] == ["dark_web"]
    assert len(data["source_statuses"]) == 1
    assert data["source_statuses"][0]["source_category"] == "dark_web"
    assert data["qualified_matches_count"] == 0


def test_cross_user_scan_isolation():
    client = TestClient(app)
    h1, img1 = _register_and_upload(client, "owner_a")
    h2, _ = _register_and_upload(client, "owner_b")

    scan_id = client.post(
        "/api/scans/general", headers=h1, json={"image_id": img1, "mpi_ranks": 1}
    ).json()["scan_id"]

    # User B cannot access User A's scan
    r_forbidden = client.get(f"/api/scans/{scan_id}", headers=h2)
    assert r_forbidden.status_code == 404


def test_authorized_instagram_import_is_searchable_only_by_its_owner():
    client = TestClient(app)
    owner, probe = _register_and_upload(client, "photo_owner")
    other, other_probe = _register_and_upload(client, "photo_other")
    _, jpeg = candidate_bytes("social_media", 0)
    added = client.post("/api/vault/upload", headers=owner,
                        files={"file": ("authorized-copy.jpg", jpeg, "image/jpeg")}).raise_for_status().json()
    request = {"image_id": added["id"], "authorized": True, "post_url": "https://instagram.com/p/DemoFixture/?demo=1"}
    assert client.post("/api/sources/instagram", headers=other, json=request).status_code == 404
    assert client.post("/api/sources/instagram", headers=owner, json={**request, "authorized": False}).status_code == 400
    saved = client.post("/api/sources/instagram", headers=owner, json=request).raise_for_status().json()
    assert saved["post_url"] == "https://www.instagram.com/p/DemoFixture/"

    scope = {"categories": ["instagram"], "mpi_ranks": 2}
    scan = client.post("/api/scans/custom", headers=owner, json={**scope, "image_id": probe}).raise_for_status().json()
    assert len(scan["rank_stats"]) == 2
    assert scan["total_candidates"] == 1
    assert scan["qualified_matches_count"] == 1
    match = scan["matches"][0]
    assert match["source_id"] == "instagram" and match["source_url"] == saved["post_url"]
    assert not match["exact_sha256_match"] and match["candidate_sha256"] == added["sha256"]
    assert client.post("/api/gpu-jobs/export", headers=owner, json={"scan_id": scan["scan_id"]}).status_code == 400
    export_request = {"scan_id": scan["scan_id"], "authorize_processing": True}
    job = client.post("/api/gpu-jobs/export", headers=owner, json=export_request)
    assert job.status_code == 200

    empty = client.post("/api/scans/custom", headers=other, json={**scope, "image_id": other_probe}).raise_for_status().json()
    assert empty["qualified_matches_count"] == 0
    assert not empty["source_statuses"][0]["available"]
    client.delete(f"/api/sources/instagram/{added['id']}", headers=owner).raise_for_status()
    review = client.get(f"/api/evidence/scans/{scan['scan_id']}/review", headers=owner).raise_for_status().json()
    assert not review["candidates"][0]["verified"]
    assert client.post("/api/gpu-jobs/export", headers=owner, json=export_request).status_code == 409


def test_scans_reject_plaintext_replacement_of_a_sealed_original():
    client = TestClient(app)
    headers, probe = _register_and_upload(client, "sealed_owner")
    with db_session() as conn:
        image = conn.execute("SELECT * FROM images WHERE id = ?", (probe,)).fetchone()
    original_path(image).write_bytes(demo_probe())
    verified = client.get(f"/api/vault/images/{probe}/verify", headers=headers).raise_for_status().json()
    assert not verified["intact"]
    assert verified["receipt"]["status"] == "ENCRYPTED_ORIGINAL_MODIFIED"
    assert client.post("/api/scans/general", headers=headers, json={"image_id": probe, "mpi_ranks": 1}).status_code == 409
