"""Create a synthetic-image GPU job in an isolated demonstration wallet."""
import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app
from mpi_engine.sources import demo_probe


def main():
    folder = Path("artifacts/demo").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    settings.DATABASE_PATH = folder / "wallet.db"
    settings.PRIVATE_EVIDENCE_DIR = folder / "private"
    settings.PRIVATE_EVIDENCE_DIR.mkdir(exist_ok=True)
    username = f"demo_{uuid.uuid4().hex[:10]}"
    password = uuid.uuid4().hex
    with TestClient(app) as client:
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


if __name__ == "__main__":
    main()
