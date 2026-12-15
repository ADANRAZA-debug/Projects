"""Tests for Authentication, Secure Image Vault, and Fingerprinting."""
import io
import os
import tempfile
from pathlib import Path
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.database import init_db
from backend.fingerprint import phash_similarity
from backend.main import app


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch):
    """Use a temporary SQLite DB and private evidence directory per test."""
    db_file = tmp_path / "test_wallet.db"
    evidence_dir = tmp_path / "private_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "DATABASE_PATH", db_file)
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", evidence_dir)
    init_db()
    yield


def _make_image_bytes(color=(120, 40, 200), size=(64, 64), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_register_login_and_unauthorized_access():
    client = TestClient(app)

    # Unauthorized access should fail with 401
    res = client.get("/api/vault/images")
    assert res.status_code == 401

    # Register
    res = client.post(
        "/api/auth/register",
        json={"username": "alice", "email": "alice@example.com", "password": "password123"},
    )
    assert res.status_code == 201
    assert res.json()["username"] == "alice"

    # Login
    res = client.post(
        "/api/auth/login",
        data={"username": "alice", "password": "password123"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]

    # Authenticated /me
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["email"] == "alice@example.com"
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_vault_upload_list_delete_and_invalid_file():
    client = TestClient(app)
    client.post(
        "/api/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": "password123"},
    )
    token = client.post(
        "/api/auth/login", data={"username": "bob", "password": "password123"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Invalid file type
    res = client.post(
        "/api/vault/upload",
        headers=headers,
        files={"file": ("bad.txt", b"not an image", "text/plain")},
    )
    assert res.status_code == 400

    # Valid PNG upload
    img_bytes = _make_image_bytes()
    res = client.post(
        "/api/vault/upload",
        headers=headers,
        files={"file": ("sample.png", img_bytes, "image/png")},
    )
    assert res.status_code == 201
    data = res.json()
    assert len(data["sha256"]) == 64
    assert len(data["phash"]) == 16
    image_id = data["id"]

    # List images
    res = client.get("/api/vault/images", headers=headers)
    assert res.status_code == 200
    assert len(res.json()) == 1

    # Delete image
    res = client.delete(f"/api/vault/images/{image_id}", headers=headers)
    assert res.status_code == 200

    # Confirm empty
    res = client.get("/api/vault/images", headers=headers)
    assert res.status_code == 200
    assert len(res.json()) == 0


def test_phash_similarity_exact_match():
    h = "a1b2c3d4e5f60718"
    assert phash_similarity(h, h) == 100.0
