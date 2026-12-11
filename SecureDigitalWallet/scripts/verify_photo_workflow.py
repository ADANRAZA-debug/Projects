"""Exercise public-photo uploads and real MPI over a running local HTTP server."""
import argparse
import hashlib
import io
import json
import secrets
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]
PHOTOS = ROOT / "datasets" / "photo_demo"
PERMALINK = "https://www.instagram.com/p/1B8Ql_ystj/"


def register(client):
    name = "photo_demo_" + uuid4().hex[:10]
    credentials = {"username": name, "password": secrets.token_urlsafe(24)}
    client.post("/api/auth/register", json={**credentials, "email": name + "@example.com"}).raise_for_status()
    token = client.post("/api/auth/login", data=credentials).raise_for_status().json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, credentials


def upload(client, headers, filename):
    path = PHOTOS / filename
    content_type = "image/png" if path.suffix == ".png" else "image/jpeg"
    content = path.read_bytes()
    response = client.post("/api/vault/upload", headers=headers, files={"file": (path.name, content, content_type)})
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["sha256"] == hashlib.sha256(content).hexdigest() and len(entry["phash"]) == 16
    return entry


def custom(client, headers, image, sources):
    response = client.post("/api/scans/custom", headers=headers, json={
        "image_id": image["id"], "categories": sources, "mpi_ranks": 2,
    })
    assert response.status_code == 201, response.text
    return response.json()


def exercise(client, output):
    assert client.get("/api/health").raise_for_status().json()["status"] == "ok"
    owner, credentials = register(client)
    other, _ = register(client)
    archived = upload(client, owner, "instagram-archived.jpg")
    exact_probe = upload(client, owner, "instagram-archived.jpg")
    near_probe = upload(client, owner, "instagram-recompressed.jpg")
    unrelated = upload(client, owner, "nasa-original.png")
    other_probe = upload(client, other, "instagram-recompressed.jpg")
    request = {"image_id": archived["id"], "post_url": PERMALINK, "authorized": True}
    assert client.post("/api/sources/instagram", headers=other, json=request).status_code == 404
    assert client.post("/api/sources/instagram", headers=owner, json={**request, "authorized": False}).status_code == 400
    source = client.post("/api/sources/instagram", headers=owner, json=request).raise_for_status().json()
    assert source["post_url"] == PERMALINK

    verification = client.get(f"/api/vault/images/{near_probe['id']}/verify", headers=owner).raise_for_status().json()
    assert verification["intact"] and verification["receipt"]["status"] == "SEALED"
    assert verification["stored_sha256"] == verification["recomputed_sha256"] == near_probe["sha256"]

    exact = custom(client, owner, exact_probe, ["instagram"])
    near = custom(client, owner, near_probe, ["instagram"])
    negative = custom(client, owner, unrelated, ["instagram"])
    unavailable = custom(client, other, other_probe, ["instagram"])
    general = client.post("/api/scans/general", headers=owner, json={
        "image_id": near_probe["id"], "mpi_ranks": 4,
    }).raise_for_status().json()
    assert exact["qualified_matches_count"] == near["qualified_matches_count"] == 1
    assert exact["matches"][0]["exact_sha256_match"]
    matched = near["matches"][0]
    assert not matched["exact_sha256_match"] and matched["similarity_score"] >= 60
    assert matched["source_url"] == PERMALINK and matched["candidate_sha256"] == archived["sha256"]
    assert near["total_candidates"] == 1 and len(near["rank_stats"]) == 2
    assert negative["qualified_matches_count"] == 0 and negative["source_statuses"][0]["available"]
    assert unavailable["qualified_matches_count"] == 0 and not unavailable["source_statuses"][0]["available"]
    assert len(general["rank_stats"]) == 4 and general["total_candidates"] == 101
    assert {source_status["source_id"] for source_status in general["source_statuses"]} == {
        "surface_web", "social_media", "deep_web", "dark_web", "instagram",
    }
    assert client.get(f"/api/scans/{near['scan_id']}", headers=other).status_code == 404

    response = client.post("/api/gpu-jobs/export", headers=owner, json={
        "scan_id": near["scan_id"], "authorize_processing": True,
    }).raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as job:
        manifest = json.loads(job.read("gpu_job/manifest.json"))
        candidate, = manifest["candidates"]
        candidate_bytes = job.read("gpu_job/images/" + candidate["filename"])
        assert candidate_bytes == (PHOTOS / "instagram-archived.jpg").read_bytes()
    output.mkdir(parents=True, exist_ok=True)
    (output / "instagram-gpu-job.zip").write_bytes(response.content)

    audit = client.get("/api/audit/verify", headers=owner).raise_for_status().json()
    assert audit["valid"]
    proof = {
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "source": {"delivery": "licensed Wikimedia Commons archive of an Instagram cross-post", "post_url": PERMALINK},
        "uploads": [archived, exact_probe, near_probe, unrelated], "integrity": verification,
        "scans": {"exact": exact, "near": near, "unrelated": negative, "inaccessible": unavailable, "general": general},
        "gpu_export": {"job_id": manifest["job_id"], "sha256": candidate["sha256"], "matches_archive_bytes": True},
        "cross_user_isolation": "passed", "audit": audit,
    }
    (output / "photo-workflow.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(f"Exact 100% | near {matched['similarity_score']}% | unrelated 0 matches | unavailable collection distinguished")
    print(f"General Scan: {general['total_candidates']} candidates on {len(general['rank_stats'])} ranks")
    return credentials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "verification")
    parser.add_argument("--local-login", type=Path, help="Optionally save disposable test account credentials outside the archive")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=150) as client:
        credentials = exercise(client, args.output)
    if args.local_login:
        with args.local_login.open("x", encoding="utf-8") as handle:
            json.dump(credentials, handle)


if __name__ == "__main__":
    main()
