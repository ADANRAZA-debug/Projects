"""Phase 3 tests: SHA-256, 64-bit pHash, 60% rule, integrity verification, and audit chain."""
import hashlib
import io
from pathlib import Path
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from backend.audit import append_audit_record, verify_audit_chain
from backend.config import settings
from backend.database import db_session, init_db
from backend.fingerprint import compute_sha256, evaluate_candidate_match, phash_similarity
from backend.main import app


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_phase3.db"
    evidence_dir = tmp_path / "private_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "DATABASE_PATH", db_file)
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", evidence_dir)
    init_db()
    yield


def _make_image_bytes(color=(90, 180, 60), size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_sha256_known_vector_and_one_byte_change():
    vec = b"abc"
    expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert compute_sha256(vec) == expected
    assert compute_sha256(b"abd") != expected


def test_phash_similarity_and_60_percent_rule():
    h1 = "0000000000000000"
    # 25 bits different -> similarity = 100 * (1 - 25/64) = 60.94% (>= 60%)
    h_60_plus = "0000000001ffffff"  # 25 bits set
    res_pass = evaluate_candidate_match("aaa", h1, "bbb", h_60_plus)
    assert res_pass["qualified"] is True
    assert res_pass["phash_similarity"] >= 60.0

    # 32 bits different -> similarity = 50.0% (< 60%)
    h_50 = "00000000ffffffff"
    res_fail = evaluate_candidate_match("aaa", h1, "bbb", h_50)
    assert res_fail["qualified"] is False
    assert res_fail["phash_similarity"] == 50.0

    # Exact SHA-256 match qualifies even if pHash were different
    res_exact = evaluate_candidate_match("same", h1, "same", h_50)
    assert res_exact["qualified"] is True
    assert res_exact["exact_sha256_match"] is True


def test_stored_image_integrity_and_tamper_detection():
    client = TestClient(app)
    client.post(
        "/api/auth/register",
        json={"username": "eve", "email": "eve@example.com", "password": "password123"},
    )
    token = client.post(
        "/api/auth/login", data={"username": "eve", "password": "password123"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res = client.post(
        "/api/vault/upload",
        headers=headers,
        files={"file": ("test.png", _make_image_bytes(), "image/png")},
    )
    assert res.status_code == 201
    image_id = res.json()["id"]

    # Original file integrity passes
    v1 = client.get(f"/api/vault/images/{image_id}/verify", headers=headers)
    assert v1.status_code == 200
    assert v1.json()["intact"] is True
    assert v1.json()["status"] == "INTACT"

    # Modify stored file on disk -> integrity fails
    with db_session() as conn:
        row = conn.execute("SELECT storage_path FROM images WHERE id = ?", (image_id,)).fetchone()
    Path(row["storage_path"]).write_bytes(b"corrupted-bytes")

    v2 = client.get(f"/api/vault/images/{image_id}/verify", headers=headers)
    assert v2.status_code == 200
    assert v2.json()["intact"] is False
    assert v2.json()["status"] == "MODIFIED"


def test_audit_chain_verification_and_tampering():
    append_audit_record("IMAGE_UPLOADED", {"image_id": "1"})
    append_audit_record("SHA256_GENERATED", {"image_id": "1", "sha256": "abc"})
    append_audit_record("PHASH_GENERATED", {"image_id": "1", "phash": "def"})

    assert verify_audit_chain()["valid"] is True

    # Deliberately tamper with record 2 payload
    with db_session() as conn:
        conn.execute("UPDATE audit_logs SET payload_json = '{\"tampered\":true}' WHERE id = 2")

    res = verify_audit_chain()
    assert res["valid"] is False
    assert res["status"] == "TAMPERING DETECTED"
    assert res["first_invalid_id"] == 2
